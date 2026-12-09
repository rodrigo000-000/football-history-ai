"""Modo sin servidor (GitHub Actions). Comandos:

  python -m app.cli producir          produce N vídeos, los sube a YouTube y actualiza el panel
  python -m app.cli conectar-youtube  conecta el canal con un código (google.com/device)
  python -m app.cli rehacer N         vuelve a montar el vídeo N y sustituye al programado
  python -m app.cli panel             regenera estado/PANEL.md
  python -m app.cli paginas DESTINO URL_BASE   exporta las páginas públicas para GitHub Pages
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app import settings_store
from app.config import env
from app.db import init_db, session_scope
from app.logs import log
from app.models import Case, ChannelStat, LogEntry, Video

ROOT = Path(__file__).resolve().parent.parent
SUMMARY = os.environ.get("GITHUB_STEP_SUMMARY")


def summary(md: str) -> None:
    print(md)
    if SUMMARY:
        with open(SUMMARY, "a", encoding="utf-8") as f:
            f.write(md + "\n")


def load_ajustes() -> dict:
    p = ROOT / "ajustes.json"
    data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    for k, v in data.items():
        if not k.startswith("_"):
            settings_store.set_value(k, v)
    # En GitHub Actions no hay panel para aprobar: la revisión se hace en YouTube Studio
    settings_store.set_value("require_manual_approval", False)
    return data


def next_slot(times: list[str]) -> datetime:
    tz = ZoneInfo(env().timezone)
    now = datetime.now(tz)
    with session_scope() as s:
        taken = {v.publish_at.replace(second=0, microsecond=0) for v in s.query(Video).filter(Video.publish_at.isnot(None)).all()}
    for d in range(0, 30):
        day = (now + timedelta(days=d)).date()
        for t in sorted(times):
            hh, mm = map(int, t.split(":"))
            slot = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if slot > now + timedelta(minutes=30) and slot.astimezone(timezone.utc).replace(tzinfo=None) not in {
                    x.replace(tzinfo=None) if x.tzinfo is None else x.astimezone(timezone.utc).replace(tzinfo=None) for x in taken}:
                return slot
    return now + timedelta(hours=2)


def cmd_producir() -> int:
    from app import automation
    from app.pipeline import orchestrator

    init_db()
    aj = load_ajustes()
    if not settings_store.get("automation_enabled"):
        summary("⏸️ Automatización desactivada en `ajustes.json` (automation_enabled = false).")
        write_panel()
        return 0
    # Los archivos intermedios no se conservan entre ejecuciones: lo que quedó a medias se cierra.
    with session_scope() as s:
        for v in s.query(Video).filter(Video.status.in_(automation.ACTIVE)).all():
            v.status, v.running = "failed", False
            v.error = (v.error or "") + "\nInterrumpido: la ejecución anterior terminó antes de acabar."
    n = int(aj.get("videos_por_ejecucion", 1))
    ok = 0
    for _ in range(n):
        with session_scope() as s:
            v = Video(status="pending")
            s.add(v)
            s.flush()
            vid = v.id
        for attempt in range(2):  # reintento dentro de la misma ejecución (los archivos siguen aquí)
            orchestrator.produce(vid)
            with session_scope() as s:
                st = s.get(Video, vid).status
            if st in ("ready", "awaiting_approval", "failed", "discarded"):
                break
        if st not in ("ready", "awaiting_approval"):
            with session_scope() as s:
                vv = s.get(Video, vid)
                vv.status = "failed"
                err = vv.error[:500]
            summary(f"❌ Vídeo #{vid} no se pudo producir: {err}")
            continue
        modo = aj.get("modo_publicacion", "programado")
        try:
            if modo == "revision":
                # se sube como privado sin fecha: lo revisas y lo publicas tú en YouTube Studio
                yid = _upload_private(vid)
                summary(f"📝 Vídeo #{vid} subido como **privado** para revisión: https://studio.youtube.com/video/{yid}/edit")
            else:
                slot = next_slot(settings_store.get("publish_times") or ["19:00"])
                yid = automation.publish(vid, slot)
                summary(f"✅ Vídeo #{vid} programado para {slot.strftime('%d/%m/%Y %H:%M')} (hora de Madrid): https://youtube.com/shorts/{yid}")
            ok += 1
        except Exception as exc:  # noqa: BLE001
            log(f"Error al subir a YouTube: {exc}", "error", vid, "youtube")
            summary(f"⚠️ Vídeo #{vid} producido pero no se pudo subir a YouTube: {exc}")
    try:
        automation.refresh_stats()
    except Exception as exc:  # noqa: BLE001
        log(f"Estadísticas: {exc}", "warn", step="stats")
    write_panel()
    return 0 if ok == n else 1


def cmd_rehacer(vid: int) -> int:
    """Vuelve a montar un vídeo (mismo guion verificado) y sustituye al que estaba programado."""
    from app import automation
    from app.pipeline import orchestrator
    from app.providers import youtube

    init_db()
    load_ajustes()
    with session_scope() as s:
        v = s.get(Video, vid)
        old_yid, old_slot = v.youtube_id, v.publish_at
        v.status, v.running, v.attempts, v.error = "fact_checked", False, 0, ""
        v.youtube_id, v.youtube_url, v.publish_at = "", "", None
    for _ in range(2):
        orchestrator.produce(vid)
        with session_scope() as s:
            st = s.get(Video, vid).status
        if st in ("ready", "awaiting_approval", "failed", "discarded"):
            break
    if st not in ("ready", "awaiting_approval"):
        with session_scope() as s:
            vv = s.get(Video, vid)
            vv.youtube_id, vv.youtube_url, vv.publish_at, vv.status = old_yid, f"https://youtube.com/shorts/{old_yid}", old_slot, "scheduled"
        summary(f"❌ No se pudo rehacer el vídeo #{vid}; se mantiene el anterior ({old_yid}).")
        write_panel()
        return 1
    tz = ZoneInfo(env().timezone)
    slot = old_slot.replace(tzinfo=timezone.utc).astimezone(tz) if old_slot and old_slot.tzinfo is None else old_slot
    if not slot or slot < datetime.now(tz) + timedelta(minutes=20):
        slot = next_slot(settings_store.get("publish_times") or ["19:00"])
    yid = automation.publish(vid, slot)
    if old_yid:
        try:
            youtube.unschedule(old_yid)
            summary(f"🗂️ Versión anterior ({old_yid}) retirada: queda privada en YouTube Studio.")
        except Exception as exc:  # noqa: BLE001
            summary(f"⚠️ No se pudo retirar la versión anterior {old_yid}: {exc}")
    summary(f"✅ Vídeo #{vid} rehecho y programado para {slot.strftime('%d/%m/%Y %H:%M')}: https://youtube.com/shorts/{yid}")
    write_panel()
    return 0


def _upload_private(vid: int) -> str:
    from app.providers import youtube

    with session_scope() as s:
        v = s.get(Video, vid)
        path, meta, thumb = Path(v.final_path), v.metadata_, Path(v.thumbnail_path) if v.thumbnail_path else None
    yid = youtube.upload(path, meta, None, thumb, privacy="private")
    with session_scope() as s:
        v = s.get(Video, vid)
        v.youtube_id, v.youtube_url, v.status = yid, f"https://youtube.com/shorts/{yid}", "scheduled"
    return yid


def cmd_conectar() -> int:
    from app.providers import youtube

    init_db()

    def show(url, code, expires):
        summary(f"## 🔑 Conectar YouTube\n\n1. Abre **{url}**\n2. Escribe este código: **`{code}`**\n"
                f"3. Elige la cuenta del canal y acepta (Configuración avanzada → Ir a… si sale el aviso).\n\n"
                f"Tienes {expires // 60} minutos. Esta ejecución espera sola hasta que termines.")
        sys.stdout.flush()

    title = youtube.device_flow(show)
    summary(f"✅ Canal conectado: **{title}**. Ya puedes cerrar esta página.")
    write_panel()
    return 0


def write_panel() -> None:
    tz = ZoneInfo(env().timezone)
    out = ROOT / "estado" / "PANEL.md"
    out.parent.mkdir(exist_ok=True)

    def fmt(dt):
        if not dt:
            return ""
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(tz).strftime("%d/%m/%Y %H:%M")

    from app.providers import youtube

    ch = None
    try:
        ch = youtube.connected_channel()
    except Exception:  # noqa: BLE001
        pass
    with session_scope() as s:
        vids = s.query(Video).order_by(Video.id.desc()).limit(40).all()
        counts = {}
        for v in s.query(Video).all():
            counts[v.status] = counts.get(v.status, 0) + 1
        used = s.query(Case).filter(Case.status == "used").count()
        rejected = s.query(Case).filter(Case.status == "rejected").count()
        errors = s.query(LogEntry).filter(LogEntry.level == "error").order_by(LogEntry.at.desc()).limit(8).all()
        last = s.query(ChannelStat).order_by(ChannelStat.at.desc()).first()
        rows = []
        for v in vids:
            title = (v.metadata_ or {}).get("title", "") or (v.case.name if v.case else "")
            link = f"[ver]({v.youtube_url})" if v.youtube_url else ""
            views = (v.stats or {}).get("viewCount", "")
            rows.append(f"| {v.id} | {fmt(v.created_at)} | {title.replace('|', '/')} | {v.status} | {fmt(v.publish_at)} | {views} | {link} |")
        errs = [f"- {fmt(e.at)} · vídeo {e.video_id or '-'} · {e.step}: {e.message[:200].replace(chr(10), ' ')}" for e in errors]
        stats = f"{last.subscribers} suscriptores · {last.views} visualizaciones · {last.videos} vídeos" if last else "sin datos aún"
    md = f"""# Panel · {env().channel_name}

_Actualizado: {datetime.now(tz).strftime('%d/%m/%Y %H:%M')} (hora de Madrid)_

**Automatización:** {'✅ activa' if settings_store.get('automation_enabled') else '⏸️ en pausa'} · **Publicación:** {settings_store.get('modo_publicacion') or 'programado'} a las {', '.join(settings_store.get('publish_times') or [])}
**Canal:** {ch['title'] if ch else '❌ sin conectar (ejecuta «Conectar YouTube» en Actions)'} · {stats}
**Coste:** 0 € (modo gratuito)

| Publicados/programados | Fallidos | Casos usados | Casos descartados |
|---|---|---|---|
| {counts.get('scheduled', 0) + counts.get('published', 0)} | {counts.get('failed', 0)} | {used} | {rejected} |

## Últimos vídeos

| # | Creado | Título | Estado | Publicación | Vistas | YouTube |
|---|---|---|---|---|---|---|
{chr(10).join(rows) or '| | | Aún no hay vídeos | | | | |'}

## Últimos errores

{chr(10).join(errs) or 'Ninguno.'}

---
Pausar: pon `"automation_enabled": false` en `ajustes.json`, o en **Actions → Producir vídeo → ··· → Disable workflow**.
"""
    out.write_text(md, encoding="utf-8")


def cmd_paginas(dest: str, base: str) -> int:
    from jinja2 import Environment, FileSystemLoader

    jenv = Environment(loader=FileSystemLoader(str(ROOT / "app" / "web" / "templates")), autoescape=True)
    d = Path(dest)
    d.mkdir(parents=True, exist_ok=True)
    ctx = {"channel": env().channel_name, "email": env().contact_email, "base": base.rstrip("/"),
           "updated": "9 de diciembre de 2026", "ext": ".html"}
    for name, tpl in [("index", "public_about.html"), ("acerca", "public_about.html"),
                      ("privacidad", "public_privacy.html"), ("condiciones", "public_terms.html")]:
        (d / f"{name}.html").write_text(jenv.get_template(tpl).render(**ctx), encoding="utf-8")
    print(f"Páginas generadas en {d}")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "producir":
        return cmd_producir()
    if cmd == "conectar-youtube":
        return cmd_conectar()
    if cmd == "rehacer":
        return cmd_rehacer(int(argv[1]))
    if cmd == "panel":
        init_db()
        load_ajustes()
        write_panel()
        return 0
    if cmd == "paginas":
        return cmd_paginas(argv[1], argv[2])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
