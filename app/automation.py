"""Lógica de automatización: cuándo producir, cuándo subir/programar y estadísticas."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from redis import Redis
from rq import Queue

from app import budget, settings_store
from app.config import env
from app.db import session_scope
from app.logs import log
from app.models import ChannelStat, Video
from app.providers import youtube

ACTIVE = ["pending", "case_selected", "researched", "scripted", "fact_checked", "voiced", "scenes_planned",
          "keyframes_done", "clips_done", "assembled", "qc_passed", "metadata_done"]


def queue() -> Queue:
    return Queue("production", connection=Redis.from_url(env().redis_url), default_timeout=3 * 3600)


def enqueue_production(video_id: int) -> None:
    queue().enqueue("app.pipeline.orchestrator.produce", video_id, job_id=f"produce-{video_id}-{int(datetime.now().timestamp())}")


def upcoming_slots(days: int) -> list[datetime]:
    cfg = settings_store.get_all()
    tz = ZoneInfo(env().timezone)
    now = datetime.now(tz)
    times = sorted(cfg["publish_times"])[: int(cfg["videos_per_day"])] or ["19:00"]
    slots = []
    for d in range(days + 1):
        day = (now + timedelta(days=d)).date()
        for t in times:
            hh, mm = map(int, t.split(":"))
            dt = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
            if dt > now + timedelta(minutes=20):
                slots.append(dt)
    return slots


def tick() -> None:
    """Se ejecuta cada 10 minutos."""
    cfg = settings_store.get_all()
    if not cfg["automation_enabled"]:
        return
    try:
        schedule_ready_videos()
    except Exception as exc:  # noqa: BLE001
        log(f"Error programando vídeos: {exc}", "error", step="scheduler")

    slots = upcoming_slots(int(cfg["buffer_days"]))
    with session_scope() as s:
        in_pipeline = s.query(Video).filter(Video.status.in_(ACTIVE)).count()
        ready = s.query(Video).filter(Video.status.in_(["ready", "awaiting_approval"])).count()
        scheduled_future = s.query(Video).filter(Video.status == "scheduled",
                                                 Video.publish_at > datetime.now(timezone.utc)).count()
        running = s.query(Video).filter(Video.running.is_(True)).count()
        retry = (s.query(Video).filter(Video.status.in_(ACTIVE), Video.running.is_(False), Video.attempts < 3,
                                       Video.updated_at < datetime.now(timezone.utc) - timedelta(minutes=30))
                 .order_by(Video.id).first())
        retry_id = retry.id if retry else None
    needed = len(slots) - scheduled_future - ready - in_pipeline
    max_par = int(cfg["max_parallel_productions"])

    if retry_id and running < max_par:
        log(f"Reanudando producción del vídeo {retry_id}", video_id=retry_id, step="scheduler")
        _touch(retry_id)
        enqueue_production(retry_id)
        running += 1
    if needed > 0 and running < max_par and in_pipeline < max_par:
        try:
            budget.ensure_budget(budget.estimate_video_cost())
        except budget.BudgetExceeded as exc:
            log(f"No se inicia nueva producción: {exc}", "warn", step="budget")
            return
        with session_scope() as s:
            v = Video(status="pending")
            s.add(v)
            s.flush()
            vid = v.id
        log("Nueva producción iniciada", video_id=vid, step="scheduler")
        enqueue_production(vid)


def _touch(video_id: int) -> None:
    with session_scope() as s:
        s.get(Video, video_id).updated_at = datetime.now(timezone.utc)


def schedule_ready_videos() -> None:
    """Sube los vídeos 'ready' a YouTube como privados con publishAt en el siguiente hueco libre."""
    with session_scope() as s:
        ready = [v.id for v in s.query(Video).filter(Video.status == "ready").order_by(Video.id).all()]
        taken = {v.publish_at.astimezone(timezone.utc).replace(second=0, microsecond=0)
                 for v in s.query(Video).filter(Video.status.in_(["scheduled", "published"]), Video.publish_at.isnot(None)).all()}
    if not ready:
        return
    free = [sl for sl in upcoming_slots(30) if sl.astimezone(timezone.utc).replace(second=0, microsecond=0) not in taken]
    for vid, slot in zip(ready, free):
        publish(vid, slot)


def publish(video_id: int, slot: datetime | None) -> str:
    with session_scope() as s:
        v = s.get(Video, video_id)
        if v.youtube_id:
            return v.youtube_id
        path, meta, thumb = Path(v.final_path), v.metadata_, Path(v.thumbnail_path) if v.thumbnail_path else None
    yt_id = youtube.upload(path, meta, slot, thumb)
    with session_scope() as s:
        v = s.get(Video, video_id)
        v.youtube_id = yt_id
        v.youtube_url = f"https://youtube.com/shorts/{yt_id}"
        v.publish_at = slot.astimezone(timezone.utc) if slot else datetime.now(timezone.utc)
        v.status = "scheduled" if slot else "published"
    log(f"Subido a YouTube {yt_id}, publicación {slot.isoformat() if slot else 'inmediata'}", video_id=video_id, step="youtube")
    return yt_id


def refresh_stats() -> None:
    if not youtube.connected_channel():
        return
    with session_scope() as s:
        vids = {v.youtube_id: v.id for v in s.query(Video).filter(Video.youtube_id != "").all()}
    if vids:
        stats = youtube.video_stats(list(vids))
        with session_scope() as s:
            for yid, st in stats.items():
                v = s.get(Video, vids[yid])
                v.stats = st
                if v.status == "scheduled" and st.get("privacyStatus") == "public":
                    v.status = "published"
    ch = youtube.channel_stats()
    with session_scope() as s:
        s.add(ChannelStat(subscribers=int(ch.get("subscriberCount", 0)), views=int(ch.get("viewCount", 0)),
                          videos=int(ch.get("videoCount", 0))))


def cleanup_intermediate(days: int = 14) -> None:
    """Borra clips intermedios de vídeos ya publicados (se conserva final.mp4 y miniatura)."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with session_scope() as s:
        vids = [v.id for v in s.query(Video).filter(Video.status == "published", Video.publish_at < cutoff).all()]
    for vid in vids:
        d = env().media_dir / f"video_{vid:05d}"
        for pattern in ("clip_*.mp4", "norm_*.mp4", "silent.mp4", "mix.m4a"):
            for f in d.glob(pattern):
                f.unlink(missing_ok=True)
