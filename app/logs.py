import logging

from app.db import session_scope
from app.models import LogEntry

_log = logging.getLogger("hca")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def log(message: str, level: str = "info", video_id: int | None = None, step: str = "") -> None:
    getattr(_log, "error" if level == "error" else ("warning" if level == "warn" else "info"))(
        f"[video={video_id}] [{step}] {message}"
    )
    try:
        with session_scope() as s:
            s.add(LogEntry(level=level, video_id=video_id, step=step, message=message[:8000]))
    except Exception:  # el log nunca debe tumbar el pipeline
        _log.exception("no se pudo guardar el log")
