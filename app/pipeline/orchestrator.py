"""Pipeline completo de producción de un vídeo. Cada paso es idempotente y guarda su
resultado en la base de datos: si algo falla, el reintento continúa donde se quedó."""
from __future__ import annotations

import difflib
import math
import re
import traceback
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from app import budget, settings_store
from app.config import env
from app.db import session_scope
from app.logs import log
from app.models import VIDEO_STEPS, Case, Scene, Video
from app.pipeline import assemble, ffmpeg, library, qc, subtitles
from app.providers import fal_video, llm, stock, tts

MAX_CASE_TRIES = 3


class StepFailed(RuntimeError):
    pass


def slugify(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:190]


def vdir(video_id: int) -> Path:
    p = env().media_dir / f"video_{video_id:05d}"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _set(video_id: int, **fields) -> None:
    with session_scope() as s:
        v = s.get(Video, video_id)
        for k, val in fields.items():
            setattr(v, k, val)


def _get(video_id: int) -> Video:
    with session_scope() as s:
        v = s.get(Video, video_id)
        s.expunge(v)
        return v


def _done(v: Video, step: str) -> bool:
    if v.status in ("ready", "awaiting_approval", "scheduled", "published"):
        return True
    return v.status in VIDEO_STEPS and VIDEO_STEPS.index(v.status) >= VIDEO_STEPS.index(step)


def full_script_text(sc: dict) -> str:
    return " ".join(sc[k].strip() for k in ("hook", "context", "story", "investigation", "ending"))


# --------------------------------------------------------------------------- pasos

def step_select_case(video_id: int) -> None:
    with session_scope() as s:
        used = [(c.slug, c.name) for c in s.query(Case).filter(Case.status.in_(["used", "rejected"])).all()]
        n_videos = s.query(Video).count()
    category = llm.CATEGORIES[n_videos % len(llm.CATEGORIES)]
    cands = llm.propose_cases(category, [n for _, n in used])
    used_slugs = [u for u, _ in used]
    for c in cands:
        slug = slugify(c["name"])
        if slug in used_slugs or difflib.get_close_matches(slug, used_slugs, n=1, cutoff=0.82):
            continue
        with session_scope() as s:
            existing = s.query(Case).filter_by(slug=slug).first()
            if existing and existing.status != "candidate":
                continue
            case = existing or Case(slug=slug, name=c["name"], country=c["country"], year=c["year"], category=c["category"])
            s.add(case)
            s.flush()
            s.get(Video, video_id).case_id = case.id
            s.get(Video, video_id).status = "case_selected"
        log(f"Caso seleccionado: {c['name']} ({c['country']}, {c['year']})", video_id=video_id, step="case")
        return
    raise StepFailed("Todos los candidatos propuestos ya se habían usado")


def _reject_case(video_id: int, reason: str) -> None:
    with session_scope() as s:
        v = s.get(Video, video_id)
        if v.case_id:
            c = s.get(Case, v.case_id)
            c.status = "rejected"
            c.reject_reason = reason[:2000]
        v.case_id = None
        v.status = "pending"
        v.script = None
        v.fact_check = None
    log(f"Caso descartado: {reason}", "warn", video_id, "case")


def step_research(video_id: int) -> None:
    v = _get(video_id)
    with session_scope() as s:
        c = s.get(Case, v.case_id)
        case = {"name": c.name, "country": c.country, "year": c.year}
    dossier = llm.research_case(case, video_id)
    strong = [f for f in dossier["facts"] if f["independent_sources"] >= 2 and not f["disputed"]]
    if not dossier["suitable"]:
        raise _CaseRejected(f"No apto: {dossier['unsuitable_reason']}")
    if len(strong) < 5 or len(dossier["sources"]) < 2:
        raise _CaseRejected(f"Documentación insuficiente ({len(strong)} hechos con ≥2 fuentes)")
    with session_scope() as s:
        c = s.get(Case, v.case_id)
        c.dossier = dossier
        c.status = "used"
        s.get(Video, video_id).status = "researched"
    log(f"Investigación completada: {len(dossier['facts'])} hechos, {len(dossier['sources'])} fuentes", video_id=video_id, step="research")


class _CaseRejected(RuntimeError):
    pass


def _dossier(video_id: int) -> dict:
    with session_scope() as s:
        v = s.get(Video, video_id)
        return s.get(Case, v.case_id).dossier


def step_script_and_check(video_id: int) -> None:
    cfg = settings_store.get_all()
    dossier = _dossier(video_id)
    feedback = ""
    for attempt in range(3):
        sc = llm.write_script(dossier, cfg["script_min_words"], cfg["script_max_words"], feedback, video_id)
        text = full_script_text(sc)
        problems = qc.text_checks(text, "Título provisional válido", cfg["script_min_words"], cfg["script_max_words"])
        if problems:
            feedback = "; ".join(problems)
            log(f"Guion intento {attempt + 1} rechazado por reglas: {feedback}", "warn", video_id, "script")
            continue
        _set(video_id, script={**sc, "full_text": text, "words": len(text.split())}, status="scripted")
        fc = llm.fact_check(text, dossier, video_id)
        if fc["passed"]:
            _set(video_id, fact_check=fc, status="fact_checked")
            log(f"Verificación superada ({len(fc['claims'])} afirmaciones)", video_id=video_id, step="factcheck")
            return
        bad = [f"«{c['text']}» → {c['verdict']}: {c['note']}" for c in fc["claims"] if c["verdict"] in ("unsupported", "contradicted")]
        feedback = fc["feedback"] + " | " + " | ".join(bad)
        _set(video_id, fact_check=fc)
        log(f"Verificación fallida intento {attempt + 1}: {feedback[:800]}", "warn", video_id, "factcheck")
    raise _CaseRejected("El guion no superó la verificación de hechos tras 3 intentos")


def step_voice(video_id: int) -> None:
    v = _get(video_id)
    res = tts.synthesize(v.script["full_text"], vdir(video_id), video_id)
    out, words = res.path, res.words
    dur = ffmpeg.duration(out)
    if 58 < dur <= 58 * 1.25:
        # acelera ligeramente la voz (sin cambiar el tono) y reescala los tiempos de las palabras
        f = dur / 57.5
        fast = out.with_name(out.stem + "_rapida" + out.suffix)
        ffmpeg.run(["-i", str(out), "-filter:a", f"atempo={f:.4f}", str(fast)])
        out = fast
        words = [subtitles.Word(w.text, w.start / f, w.end / f) for w in words]
        log(f"Narración de {dur:.1f}s acelerada x{f:.2f}", "warn", video_id, "voice")
        dur = ffmpeg.duration(out)
    if dur > 64:
        # demasiado larga incluso acelerada: se vuelve a escribir un guion más corto
        _set(video_id, status="researched", script=None, fact_check=None)
        raise StepFailed(f"Narración demasiado larga ({dur:.1f}s). Se reescribirá el guion más corto.")
        raise StepFailed(f"Narración demasiado larga ({dur:.1f}s). Reduce palabras o sube la velocidad de voz.")
    if dur < 35:
        raise StepFailed(f"Narración demasiado corta ({dur:.1f}s)")
    _set(video_id, status="voiced", voice={
        "path": str(out), "duration": dur, "words": [[w.text, w.start, w.end] for w in words],
        "engine": res.engine, "attribution": res.attribution,
    })
    log(f"Narración generada con {res.engine}: {dur:.1f}s, {len(words)} palabras", video_id=video_id, step="voice")


def _words(v: Video) -> list[subtitles.Word]:
    return [subtitles.Word(t, s, e) for t, s, e in v.voice["words"]]


NARRATION_DELAY = 0.25
TAIL = 1.2


def step_plan_scenes(video_id: int) -> None:
    v = _get(video_id)
    cfg = settings_store.get_all()
    total = v.voice["duration"] + NARRATION_DELAY + TAIL
    n = max(6, math.ceil(total / (cfg["clip_seconds"] - 0.3)))
    plan = llm.plan_scenes(v.script, _dossier(video_id), n, cfg["visual_style"], library.sfx_names(), video_id)
    scenes = plan["scenes"][:n]
    words = _words(v)
    # Alinear el inicio de cada plano con la frase de narración que acompaña
    starts: list[float] = []
    wi = 0
    for i, sc in enumerate(scenes):
        even = i * total / len(scenes)
        idx = subtitles.find_phrase_start(words, sc["narration_excerpt"], wi)
        t = words[idx].start + NARRATION_DELAY if idx is not None else even
        if i == 0:
            t = 0.0
        if starts and (t <= starts[-1] + 2.5 or t > even + 4):
            t = max(even, starts[-1] + 2.5)
        if idx is not None:
            wi = idx
        starts.append(t)
    durs = [(starts[i + 1] if i + 1 < len(starts) else total) - starts[i] for i in range(len(starts))]
    if max(durs) > cfg["clip_seconds"] * 1.15 - assemble.XFADE:  # alineación irregular: reparto uniforme
        starts = [i * total / len(scenes) for i in range(len(scenes))]
        durs = [total / len(scenes)] * len(scenes)
    with session_scope() as s:
        s.query(Scene).filter_by(video_id=video_id).delete()
        for i, (sc, st, d) in enumerate(zip(scenes, starts, durs)):
            s.add(Scene(video_id=video_id, idx=i, section=sc["section"], start_s=st, duration_s=d,
                        image_prompt=sc["image_prompt"], motion_prompt=sc["motion_prompt"], sfx=sc["sfx"],
                        caption=(sc.get("caption") or "")[:120], stock_queries=sc.get("stock_queries") or []))
        vv = s.get(Video, video_id)
        vv.scene_plan = {"character_bible": plan["character_bible"], "total": total}
        vv.status = "scenes_planned"
    log(f"Plan de {len(scenes)} escenas listo", video_id=video_id, step="scenes")


def _scenes(video_id: int) -> list[Scene]:
    with session_scope() as s:
        rows = s.query(Scene).filter_by(video_id=video_id).order_by(Scene.idx).all()
        for r in rows:
            s.expunge(r)
        return rows


def step_stock(video_id: int) -> None:
    """Modo gratuito: un clip de archivo real (Pexels/Pixabay) por plano."""
    taken: set[str] = set()
    # casos anteriores a 1950: preferir metraje histórico real de Wikimedia Commons
    archival = assemble.grade_for_period(_dossier(video_id).get("period", "")) == "bw"
    for sc in _scenes(video_id):
        if sc.clip_path and Path(sc.clip_path).exists():
            taken.add(f"{(sc.stock_info or {}).get('source')}:{(sc.stock_info or {}).get('source_id')}")
            continue
        generic = ["dark alley night", "rain window night", "old documents desk", "candle dark room", "fog street"]
        queries = list(dict.fromkeys((sc.stock_queries or []) + [generic[sc.idx % len(generic)]]))
        clip = vdir(video_id) / f"clip_{sc.idx:02d}.mp4"
        info = stock.find_and_download(queries, min(sc.duration_s, 4.0), clip, video_id, taken, prefer_archival=archival)
        taken.add(f"{info['source']}:{info['source_id']}")
        key = vdir(video_id) / f"key_{sc.idx:02d}.jpg"
        ffmpeg.run(["-ss", "1", "-i", str(clip), "-frames:v", "1", "-q:v", "3", str(key)])
        with session_scope() as s:
            row = s.get(Scene, sc.id)
            row.clip_path, row.keyframe_path, row.clip_url = str(clip), str(key), info["page_url"]
            row.provider = info["source"]
            row.stock_info = {k: info[k] for k in ("source", "source_id", "page_url", "author", "license", "query")}
        if info["source"] == "wikimedia":
            # metraje histórico real: se avisa de que no es del caso
            log(f"Plano {sc.idx}: metraje de archivo de Wikimedia ({info['license']})", video_id=video_id, step="stock")
    _set(video_id, status="clips_done")
    log("Clips de archivo descargados (Pixabay/Pexels/Wikimedia)", video_id=video_id, step="stock")


def step_keyframes(video_id: int) -> None:
    if settings_store.get("visual_mode") != "ai":
        return step_stock(video_id)
    v = _get(video_id)
    style = settings_store.get("visual_style")
    bible = v.scene_plan["character_bible"]
    seed = 1000 + video_id

    def work(sc: Scene):
        prompt = (f"{sc.image_prompt}. Characters: {bible}. Style: {style}. Vertical 9:16 frame, photorealistic, "
                  "no text, no letters, no watermark, no gore, no blood, no weapons.")
        url, path = fal_video.keyframe(prompt, vdir(video_id) / f"key_{sc.idx:02d}.jpg", video_id, seed)
        return sc.id, url, str(path)

    pending = [sc for sc in _scenes(video_id) if not sc.keyframe_url]
    with ThreadPoolExecutor(max_workers=4) as ex:
        for fut in as_completed([ex.submit(work, sc) for sc in pending]):
            sid, url, path = fut.result()
            with session_scope() as s:
                row = s.get(Scene, sid)
                row.keyframe_url, row.keyframe_path = url, path
    _set(video_id, status="keyframes_done")
    log("Fotogramas clave generados", video_id=video_id, step="keyframes")


def step_clips(video_id: int) -> None:
    def work(sc: Scene):
        prompt = (f"{sc.motion_prompt}. Realistic natural human motion, cinematic camera movement, "
                  "consistent characters, no text, no violence.")
        last_exc = None
        for _ in range(2):
            try:
                url, path, prov = fal_video.animate(sc.keyframe_url, prompt, sc.duration_s + assemble.XFADE,
                                                    vdir(video_id) / f"clip_{sc.idx:02d}.mp4", video_id)
                return sc.id, url, str(path), prov
            except budget.BudgetExceeded:
                raise
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                log(f"Clip {sc.idx} falló, reintentando: {exc}", "warn", video_id, "clips")
        raise StepFailed(f"Clip {sc.idx} falló: {last_exc}")

    pending = [sc for sc in _scenes(video_id) if not sc.clip_path or not Path(sc.clip_path).exists()]
    with ThreadPoolExecutor(max_workers=4) as ex:
        for fut in as_completed([ex.submit(work, sc) for sc in pending]):
            sid, url, path, prov = fut.result()
            with session_scope() as s:
                row = s.get(Scene, sid)
                row.clip_url, row.clip_path, row.provider = url, path, prov
                row.attempts += 1
    _set(video_id, status="clips_done")
    log("Clips animados generados", video_id=video_id, step="clips")


def step_assemble(video_id: int) -> None:
    v = _get(video_id)
    cfg = settings_store.get_all()
    d = vdir(video_id)
    scenes = _scenes(video_id)
    total = v.scene_plan["total"]
    stock_mode = cfg["visual_mode"] != "ai"
    grade = assemble.grade_for_period(_dossier(video_id).get("period", "")) if stock_mode else "none"
    norm = [assemble.normalize_clip(Path(sc.clip_path), d / f"norm_{sc.idx:02d}.mp4", sc.duration_s + assemble.XFADE, grade)
            for sc in scenes]
    silent = assemble.concat_with_transitions(norm, [sc.duration_s for sc in scenes], [sc.section for sc in scenes], d / "silent.mp4")
    sfx = []
    if cfg["sfx_enabled"]:
        for sc in scenes:
            p = library.sfx_path(sc.sfx) if sc.sfx else None
            if p:
                sfx.append((p, sc.start_s))
    music = library.pick_music(video_id)
    if not music:
        log("Sin música disponible: se monta sin música", "warn", video_id, "assemble")
    audio = assemble.mix_audio(Path(v.voice["path"]), music, sfx, total, NARRATION_DELAY, cfg["music_volume_db"], d / "mix.m4a")
    fonts = env().assets_dir / "fonts"
    font = subtitles.FONT if any(fonts.glob("Montserrat*")) else subtitles.FALLBACK_FONT
    captions = [(sc.start_s, sc.duration_s, sc.caption) for sc in scenes if sc.caption][:4]
    label = "Imágenes ilustrativas" if stock_mode else "Recreación ilustrativa · IA"
    n_events = subtitles.build_ass(_words(v), v.script.get("highlight_words", []), d / "subs.ass",
                                   offset=NARRATION_DELAY, font=font, total_duration=total, label=label,
                                   captions=captions)
    final = assemble.final_render(silent, audio, d / "subs.ass", fonts, total, d / "final.mp4")
    _set(video_id, status="assembled", final_path=str(final), duration_s=ffmpeg.duration(final),
         qc_report={"ass_events": n_events, "music": str(music) if music else ""})
    log(f"Vídeo montado ({total:.1f}s)", video_id=video_id, step="assemble")


def step_qc(video_id: int) -> None:
    v = _get(video_id)
    rep = qc.video_checks(Path(v.final_path), (v.qc_report or {}).get("ass_events", 0), v.script["words"])
    rep["music"] = (v.qc_report or {}).get("music", "")
    rep["ass_events"] = (v.qc_report or {}).get("ass_events", 0)
    if not rep["passed"]:
        _set(video_id, qc_report=rep)
        raise StepFailed("Control de calidad: " + "; ".join(rep["errors"]))
    _set(video_id, qc_report=rep, status="qc_passed")
    log("Control de calidad superado", video_id=video_id, step="qc")


def step_metadata(video_id: int) -> None:
    v = _get(video_id)
    cfg = settings_store.get_all()
    dossier = _dossier(video_id)
    for _ in range(2):
        meta = llm.make_metadata(v.script["full_text"], dossier, cfg["channel_tagline"], video_id)
        probs = qc.text_checks(v.script["full_text"], meta["title"], cfg["script_min_words"], cfg["script_max_words"])
        if meta["title_is_accurate"] and not probs:
            break
    else:
        raise StepFailed("No se generó un título fiel y no engañoso")
    stock_mode = cfg["visual_mode"] != "ai"
    disclaimer = ("⚠️ Imágenes de archivo ilustrativas: no corresponden a los hechos reales. Narración con voz sintética."
                  if stock_mode else "⚠️ Recreación ilustrativa generada con IA. Las imágenes no son de los hechos reales.")
    meta["description"] = meta["description"].replace(
        "⚠️ Recreación ilustrativa generada con IA. Las imágenes no son de los hechos reales.", disclaimer)
    if disclaimer not in meta["description"]:
        meta["description"] = disclaimer + "\n\n" + meta["description"]
    if stock_mode:
        cred = stock.credits(video_id)
        if cred:
            meta["description"] += "\n\nVídeos de archivo: " + "; ".join(cred) + "."
    music = (v.qc_report or {}).get("music", "")
    attribution = (v.voice or {}).get("attribution", "")
    if attribution and attribution not in meta["title"]:
        # requisito del plan gratuito de ElevenLabs
        meta["title"] = (meta["title"][: 100 - len(attribution) - 3] + " · " + attribution)
    meta["synthetic_media"] = not stock_mode
    meta["music_file"] = Path(music).name if music else ""
    tags = " ".join(h if h.startswith("#") else f"#{h}" for h in meta["hashtags"])
    if "#Shorts" not in meta["description"]:
        meta["description"] += f"\n\n{tags}"
    scenes = _scenes(video_id)
    thumb = vdir(video_id) / "thumbnail.jpg"
    fonts = list((env().assets_dir / "fonts").glob("Montserrat*.ttf"))
    font_file = fonts[0] if fonts else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    assemble.thumbnail(Path(scenes[0].keyframe_path), meta["thumbnail_text"], font_file, thumb)
    final_status = "awaiting_approval" if cfg["require_manual_approval"] else "ready"
    _set(video_id, metadata_=meta, thumbnail_path=str(thumb), status=final_status)
    log(f"Metadatos listos: {meta['title']} → {final_status}", video_id=video_id, step="metadata")


STEPS = [
    ("case_selected", step_select_case),
    ("researched", step_research),
    ("fact_checked", step_script_and_check),
    ("voiced", step_voice),
    ("scenes_planned", step_plan_scenes),
    ("keyframes_done", step_keyframes),
    ("clips_done", step_clips),
    ("assembled", step_assemble),
    ("qc_passed", step_qc),
    ("metadata_done", step_metadata),
]


def produce(video_id: int) -> None:
    with session_scope() as s:
        v = s.get(Video, video_id)
        if v.running:
            return
        v.running = True
        v.error = ""
    try:
        case_tries = 0
        i = 0
        while i < len(STEPS):
            name, fn = STEPS[i]
            v = _get(video_id)
            if v.status in ("discarded", "failed"):
                return
            if _done(v, name) and not (name == "case_selected" and v.case_id is None):
                i += 1
                continue
            try:
                fn(video_id)
                i += 1
            except _CaseRejected as exc:
                case_tries += 1
                _reject_case(video_id, str(exc))
                if case_tries >= MAX_CASE_TRIES:
                    raise StepFailed(f"{MAX_CASE_TRIES} casos descartados seguidos") from exc
                i = 0
    except budget.BudgetExceeded as exc:
        _set(video_id, error=str(exc))
        log(str(exc), "error", video_id, "budget")
    except Exception as exc:  # noqa: BLE001
        with session_scope() as s:
            vv = s.get(Video, video_id)
            vv.attempts += 1
            vv.error = f"{exc}\n{traceback.format_exc()[-3000:]}"
            if vv.attempts >= 3:
                vv.status = "failed"
        log(f"Error: {exc}", "error", video_id, "pipeline")
    finally:
        _set(video_id, running=False)
