"""Panel de administración (FastAPI + plantillas Jinja). Protegido con usuario/contraseña."""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.templating import Jinja2Templates
from sqlalchemy import func

from app import automation, budget, settings_store
from app.config import env
from app.db import init_db, session_scope
from app.logs import log
from app.models import Case, ChannelStat, CostEntry, LogEntry, Scene, Video
from app.pipeline import library
from app.providers import elevenlabs, llm, youtube

app = FastAPI(title="History Crime AI")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
security = HTTPBasic()

STATUS_LABELS = {
    "pending": "En cola", "case_selected": "Caso elegido", "researched": "Investigado", "scripted": "Guion",
    "fact_checked": "Verificado", "voiced": "Voz lista", "scenes_planned": "Escenas planificadas",
    "keyframes_done": "Fotogramas", "clips_done": "Clips", "assembled": "Montado", "qc_passed": "QC ok",
    "metadata_done": "Metadatos", "awaiting_approval": "Pendiente de aprobación", "ready": "Listo",
    "scheduled": "Programado", "published": "Publicado", "failed": "Fallido", "discarded": "Descartado",
}
templates.env.globals["STATUS_LABELS"] = STATUS_LABELS


def auth(creds: HTTPBasicCredentials = Depends(security)) -> str:
    e = env()
    if not e.admin_password:
        raise HTTPException(500, "Configura ADMIN_PASSWORD en .env")
    ok = secrets.compare_digest(creds.username, e.admin_user) and secrets.compare_digest(creds.password, e.admin_password)
    if not ok:
        raise HTTPException(401, "No autorizado", headers={"WWW-Authenticate": "Basic"})
    return creds.username


@app.on_event("startup")
def _startup() -> None:
    init_db()


def render(request: Request, name: str, **ctx):
    ctx.setdefault("automation_enabled", settings_store.get("automation_enabled"))
    return templates.TemplateResponse(request, name, ctx)


def _public(request: Request, name: str):
    e = env()
    return templates.TemplateResponse(request, name, {"channel": e.channel_name, "email": e.contact_email,
                                                      "base": e.public_base_url.rstrip("/"),
                                                      "updated": "9 de diciembre de 2026", "ext": ""})


@app.get("/acerca", response_class=HTMLResponse)
def about(request: Request):
    """Página pública (sin contraseña): página principal exigida por Google OAuth."""
    return _public(request, "public_about.html")


@app.get("/privacidad", response_class=HTMLResponse)
def privacy(request: Request):
    """Política de privacidad pública exigida por Google OAuth."""
    return _public(request, "public_privacy.html")


@app.get("/condiciones", response_class=HTMLResponse)
def terms(request: Request):
    return _public(request, "public_terms.html")


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, _: str = Depends(auth)):
    with session_scope() as s:
        counts = dict(s.query(Video.status, func.count()).group_by(Video.status).all())
        upcoming = (s.query(Video).filter(Video.status == "scheduled").order_by(Video.publish_at).limit(8).all())
        recent_errors = s.query(LogEntry).filter(LogEntry.level == "error").order_by(LogEntry.at.desc()).limit(6).all()
        last_ch = s.query(ChannelStat).order_by(ChannelStat.at.desc()).first()
        upcoming = [dict(id=v.id, title=(v.metadata_ or {}).get("title", ""), at=v.publish_at, url=v.youtube_url) for v in upcoming]
        recent_errors = [dict(at=e.at, video_id=e.video_id, step=e.step, msg=e.message[:300]) for e in recent_errors]
        last_ch = dict(subs=last_ch.subscribers, views=last_ch.views, videos=last_ch.videos) if last_ch else None
    in_progress = sum(counts.get(k, 0) for k in automation.ACTIVE)
    cfg = settings_store.get_all()
    return render(request, "dashboard.html", counts=counts, in_progress=in_progress, upcoming=upcoming,
                  errors=recent_errors, channel=last_ch, cfg=cfg,
                  spent_day=budget.spent("day"), spent_month=budget.spent("month"),
                  by_provider=budget.spent_by_provider(30), estimate=budget.estimate_video_cost(),
                  provider=settings_store.video_provider())


@app.post("/automation/toggle")
def toggle(_: str = Depends(auth)):
    new = not settings_store.get("automation_enabled")
    settings_store.set_value("automation_enabled", new)
    log(f"Automatización {'ACTIVADA' if new else 'PAUSADA'} desde el panel", step="panel")
    return RedirectResponse("/", 303)


@app.get("/videos", response_class=HTMLResponse)
def videos(request: Request, status: str = "", _: str = Depends(auth)):
    with session_scope() as s:
        q = s.query(Video).order_by(Video.id.desc())
        if status:
            q = q.filter(Video.status == status)
        rows = [dict(id=v.id, status=v.status, running=v.running, title=(v.metadata_ or {}).get("title", ""),
                     case=v.case.name if v.case else "", created=v.created_at, publish_at=v.publish_at,
                     url=v.youtube_url, error=v.error[:160], views=(v.stats or {}).get("viewCount"),
                     cost=s.query(func.coalesce(func.sum(CostEntry.usd), 0)).filter(CostEntry.video_id == v.id).scalar())
                for v in q.limit(300).all()]
    return render(request, "videos.html", rows=rows, status=status)


@app.post("/videos/new")
def new_video(_: str = Depends(auth)):
    budget.ensure_budget(budget.estimate_video_cost())
    with session_scope() as s:
        v = Video(status="pending")
        s.add(v)
        s.flush()
        vid = v.id
    automation.enqueue_production(vid)
    log("Producción lanzada manualmente", video_id=vid, step="panel")
    return RedirectResponse(f"/videos/{vid}", 303)


@app.get("/videos/{vid}", response_class=HTMLResponse)
def video_detail(request: Request, vid: int, _: str = Depends(auth)):
    with session_scope() as s:
        v = s.get(Video, vid)
        if not v:
            raise HTTPException(404)
        scenes = s.query(Scene).filter_by(video_id=vid).order_by(Scene.idx).all()
        logs_ = s.query(LogEntry).filter_by(video_id=vid).order_by(LogEntry.at).all()
        costs = s.query(CostEntry).filter_by(video_id=vid).order_by(CostEntry.at).all()
        ctx = dict(
            v=dict(id=v.id, status=v.status, running=v.running, error=v.error, script=v.script, fact_check=v.fact_check,
                   meta=v.metadata_, qc=v.qc_report, final=bool(v.final_path), thumb=bool(v.thumbnail_path),
                   publish_at=v.publish_at, url=v.youtube_url, stats=v.stats, attempts=v.attempts,
                   case=dict(name=v.case.name, dossier=v.case.dossier) if v.case else None),
            scenes=[dict(idx=x.idx, section=x.section, start=x.start_s, dur=x.duration_s, image=x.image_prompt,
                         motion=x.motion_prompt, sfx=x.sfx, key=bool(x.keyframe_path), clip=bool(x.clip_path),
                         provider=x.provider) for x in scenes],
            logs=[dict(at=x.at, level=x.level, step=x.step, msg=x.message) for x in logs_],
            costs=[dict(at=x.at, provider=x.provider, kind=x.kind, usd=x.usd, detail=x.detail) for x in costs],
            total_cost=sum(x.usd for x in costs),
        )
    return render(request, "video.html", **ctx)


def _media_path(vid: int, name: str) -> Path:
    allowed = {"final": "final.mp4", "thumb": "thumbnail.jpg", "audio": "narration.mp3"}
    if name.startswith("key_") or name.startswith("clip_"):
        p = env().media_dir / f"video_{vid:05d}" / Path(name).name
    else:
        p = env().media_dir / f"video_{vid:05d}" / allowed.get(name, "__none__")
    if not p.exists():
        raise HTTPException(404)
    return p


@app.get("/media/{vid}/{name}")
def media(vid: int, name: str, _: str = Depends(auth)):
    return FileResponse(_media_path(vid, name))


@app.post("/videos/{vid}/approve")
def approve(vid: int, _: str = Depends(auth)):
    with session_scope() as s:
        v = s.get(Video, vid)
        if v.status == "awaiting_approval":
            v.status = "ready"
    log("Aprobado manualmente", video_id=vid, step="panel")
    return RedirectResponse(f"/videos/{vid}", 303)


@app.post("/videos/{vid}/publish-now")
def publish_now(vid: int, _: str = Depends(auth)):
    with session_scope() as s:
        if s.get(Video, vid).status not in ("ready", "awaiting_approval"):
            raise HTTPException(400, "El vídeo no está listo")
    automation.publish(vid, None)
    return RedirectResponse(f"/videos/{vid}", 303)


@app.post("/videos/{vid}/discard")
def discard(vid: int, _: str = Depends(auth)):
    with session_scope() as s:
        v = s.get(Video, vid)
        if v.youtube_id:
            raise HTTPException(400, "Ya está en YouTube: elimínalo o hazlo privado desde YouTube Studio")
        v.status = "discarded"
    log("Descartado manualmente", video_id=vid, step="panel")
    return RedirectResponse(f"/videos/{vid}", 303)


@app.post("/videos/{vid}/retry")
def retry(vid: int, _: str = Depends(auth)):
    with session_scope() as s:
        v = s.get(Video, vid)
        if v.status == "failed":
            # vuelve al último paso completado según los datos guardados
            v.status = "metadata_done" if v.metadata_ else ("assembled" if v.final_path else ("voiced" if v.voice else "pending"))
            if v.status == "pending":
                v.case_id = None
        v.attempts = 0
        v.error = ""
    automation.enqueue_production(vid)
    return RedirectResponse(f"/videos/{vid}", 303)


@app.get("/cases", response_class=HTMLResponse)
def cases(request: Request, _: str = Depends(auth)):
    with session_scope() as s:
        rows = [dict(id=c.id, name=c.name, country=c.country, year=c.year, category=c.category, status=c.status,
                     reason=c.reject_reason, sources=len((c.dossier or {}).get("sources", [])), at=c.created_at)
                for c in s.query(Case).order_by(Case.id.desc()).limit(500).all()]
    return render(request, "cases.html", rows=rows)


@app.get("/costs", response_class=HTMLResponse)
def costs(request: Request, _: str = Depends(auth)):
    since = datetime.now(timezone.utc) - timedelta(days=30)
    with session_scope() as s:
        daily = s.query(func.date(CostEntry.at), CostEntry.provider, func.sum(CostEntry.usd)).filter(
            CostEntry.at >= since).group_by(func.date(CostEntry.at), CostEntry.provider).all()
        kinds = s.query(CostEntry.provider, CostEntry.kind, func.count(), func.sum(CostEntry.units), func.sum(CostEntry.usd)).filter(
            CostEntry.at >= since).group_by(CostEntry.provider, CostEntry.kind).all()
    table: dict[str, dict[str, float]] = {}
    for d, p, usd in daily:
        table.setdefault(str(d), {})[p] = float(usd or 0)
    eleven = None
    try:
        sub = elevenlabs.subscription()
        eleven = dict(tier=sub.get("tier"), used=sub.get("character_count"), limit=sub.get("character_limit"),
                      reset=sub.get("next_character_count_reset_unix"))
    except Exception as exc:  # noqa: BLE001
        eleven = dict(error=str(exc))
    return render(request, "costs.html", table=dict(sorted(table.items(), reverse=True)),
                  kinds=[dict(provider=p, kind=k, n=n, units=u, usd=float(x or 0)) for p, k, n, u, x in kinds],
                  spent_day=budget.spent("day"), spent_month=budget.spent("month"),
                  cfg=settings_store.get_all(), eleven=eleven)


NUMERIC = {"videos_per_day", "buffer_days", "max_parallel_productions", "budget_daily_usd", "budget_monthly_usd",
           "target_duration_s", "script_min_words", "script_max_words", "elevenlabs_stability", "elevenlabs_similarity",
           "elevenlabs_style", "elevenlabs_speed", "music_volume_db", "clip_seconds", "price_image_usd",
           "price_tts_per_1k_chars", "price_llm_input_per_mtok", "price_llm_output_per_mtok", "price_web_search_per_1k",
           "piper_length_scale"}
BOOL = {"require_manual_approval", "sfx_enabled"}
TEXT = {"elevenlabs_voice_id", "elevenlabs_model_id", "video_provider", "visual_style", "llm_model", "llm_effort",
        "image_endpoint", "youtube_category_id", "channel_tagline", "llm_provider", "gemini_model",
        "gemini_search_model", "edge_voice", "edge_rate", "edge_pitch", "piper_voice", "elevenlabs_plan",
        "visual_mode", "audio_source"}


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0, _: str = Depends(auth)):
    voices = []
    try:
        voices = elevenlabs.list_voices()
    except Exception:  # noqa: BLE001
        pass
    return render(request, "settings.html", cfg=settings_store.get_all(), voices=voices, saved=saved,
                  providers=settings_store.get("video_providers"))


@app.post("/settings")
async def settings_save(request: Request, _: str = Depends(auth)):
    form = await request.form()
    for k in NUMERIC:
        if k in form and str(form[k]).strip() != "":
            val = float(form[k])
            settings_store.set_value(k, int(val) if val.is_integer() and k not in {"budget_daily_usd", "budget_monthly_usd"} else val)
    for k in BOOL:
        settings_store.set_value(k, form.get(k) == "on")
    for k in TEXT:
        if k in form:
            settings_store.set_value(k, str(form[k]).strip())
    if "publish_times" in form:
        times = [t.strip() for t in str(form["publish_times"]).split(",") if t.strip()]
        for t in times:
            datetime.strptime(t, "%H:%M")
        settings_store.set_value("publish_times", times)
    if "tts_engines" in form:
        engines = [t.strip() for t in str(form["tts_engines"]).split(",") if t.strip() in ("edge", "piper", "elevenlabs")]
        settings_store.set_value("tts_engines", engines or ["edge", "piper"])
    if "youtube_default_tags" in form:
        settings_store.set_value("youtube_default_tags", [t.strip() for t in str(form["youtube_default_tags"]).split(",") if t.strip()])
    if form.get("video_providers_json", "").strip():
        settings_store.set_value("video_providers", json.loads(str(form["video_providers_json"])))
    log("Ajustes guardados", step="panel")
    return RedirectResponse("/settings?saved=1", 303)


@app.get("/integrations", response_class=HTMLResponse)
def integrations(request: Request, msg: str = "", _: str = Depends(auth)):
    e = env()
    return render(request, "integrations.html", msg=msg, channel=youtube.connected_channel(),
                  keys=dict(gemini=bool(e.gemini_api_key), stock=bool(e.pexels_api_key or e.pixabay_api_key),
                            anthropic=bool(e.anthropic_api_key), elevenlabs=bool(e.elevenlabs_api_key), fal=bool(e.fal_key),
                            google=bool(e.google_client_id and e.google_client_secret), secret=bool(e.secret_key)),
                  redirect_uri=e.public_base_url.rstrip("/") + youtube.REDIRECT_PATH,
                  music=[p.name for p in library.music_tracks()])


@app.post("/integrations/test/{name}")
def test_integration(name: str, _: str = Depends(auth)):
    try:
        if name == "gemini":
            from app.providers import gemini
            msg = gemini.ping()
        elif name == "stock":
            from app.providers import stock
            msg = stock.ping()
        elif name == "voz":
            from app.providers import tts
            import tempfile
            from pathlib import Path as _P
            r = tts.synthesize("Este caso permaneció sin resolver durante décadas.", _P(tempfile.mkdtemp()), None)
            msg = f"OK · voz generada con {r.engine} ({len(r.words)} palabras con tiempos)"
        elif name == "anthropic":
            msg = llm.client().models.retrieve("claude-opus-5-5").id
        elif name == "elevenlabs":
            sub = elevenlabs.subscription()
            msg = f"OK · plan {sub.get('tier')} · {sub.get('character_count')}/{sub.get('character_limit')} caracteres"
        elif name == "youtube":
            ch = youtube.channel_stats()
            msg = f"OK · {ch['title']} · {ch.get('subscriberCount')} suscriptores"
        elif name == "fal":
            import fal_client  # noqa: F401
            msg = "Clave presente. fal.ai no tiene endpoint gratuito de prueba: se valida en la primera generación."
        else:
            raise HTTPException(404)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        msg = f"ERROR {name}: {exc}"
    return RedirectResponse(f"/integrations?msg={msg[:300]}", 303)


@app.post("/library/bootstrap")
def bootstrap_library(_: str = Depends(auth)):
    library.ensure_music()
    for n in library.sfx_names():
        library.sfx_path(n)
    return RedirectResponse("/integrations?msg=Biblioteca de música y efectos generada", 303)


@app.get("/integrations/youtube/connect")
def yt_connect(_: str = Depends(auth)):
    state = secrets.token_urlsafe(24)
    url, verifier = youtube.auth_url(state)
    settings_store.set_value("_oauth_pending", {"state": state, "verifier": verifier})
    return RedirectResponse(url, 302)


@app.get(youtube.REDIRECT_PATH)
def yt_callback(request: Request, state: str = "", _: str = Depends(auth)):
    pending = settings_store.get("_oauth_pending") or {}
    if not state or state != pending.get("state"):
        raise HTTPException(400, "Estado OAuth no válido")
    url = env().public_base_url.rstrip("/") + youtube.REDIRECT_PATH + "?" + request.url.query
    title = youtube.finish_auth(url, state, pending.get("verifier", ""))
    settings_store.set_value("_oauth_pending", {})
    log(f"Canal de YouTube conectado: {title}", step="youtube")
    return RedirectResponse(f"/integrations?msg=Canal conectado: {title}", 303)


@app.get("/logs", response_class=HTMLResponse)
def logs(request: Request, level: str = "", _: str = Depends(auth)):
    with session_scope() as s:
        q = s.query(LogEntry).order_by(LogEntry.at.desc())
        if level:
            q = q.filter(LogEntry.level == level)
        rows = [dict(at=x.at, level=x.level, video_id=x.video_id, step=x.step, msg=x.message) for x in q.limit(400).all()]
    return render(request, "logs.html", rows=rows, level=level)


@app.get("/stats", response_class=HTMLResponse)
def stats(request: Request, _: str = Depends(auth)):
    with session_scope() as s:
        ch = [dict(at=c.at, subs=c.subscribers, views=c.views, videos=c.videos)
              for c in s.query(ChannelStat).order_by(ChannelStat.at.desc()).limit(120).all()]
        vids = [dict(id=v.id, title=(v.metadata_ or {}).get("title", ""), url=v.youtube_url, at=v.publish_at,
                     views=int((v.stats or {}).get("viewCount", 0)), likes=int((v.stats or {}).get("likeCount", 0)),
                     comments=int((v.stats or {}).get("commentCount", 0)))
                for v in s.query(Video).filter(Video.youtube_id != "").all()]
    vids.sort(key=lambda x: x["views"], reverse=True)
    return render(request, "stats.html", channel=ch, vids=vids)
