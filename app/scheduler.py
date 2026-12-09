"""Programador 24/7: decide cuándo producir, programa subidas y refresca estadísticas."""
import logging

from apscheduler.schedulers.blocking import BlockingScheduler

from app import automation
from app.config import env
from app.db import init_db
from app.logs import log


def safe(fn):
    def wrapper():
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            log(f"{fn.__name__}: {exc}", "error", step="scheduler")
    wrapper.__name__ = fn.__name__
    return wrapper


def main() -> None:
    init_db()
    logging.getLogger("apscheduler").setLevel(logging.WARNING)
    sch = BlockingScheduler(timezone=env().timezone)
    sch.add_job(safe(automation.tick), "interval", minutes=10, id="tick", max_instances=1, coalesce=True)
    sch.add_job(safe(automation.refresh_stats), "interval", hours=6, id="stats", max_instances=1)
    sch.add_job(safe(automation.cleanup_intermediate), "cron", hour=4, id="cleanup")
    log("Programador iniciado", step="scheduler")
    sch.start()


if __name__ == "__main__":
    main()
