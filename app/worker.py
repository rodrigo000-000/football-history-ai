"""Proceso trabajador: ejecuta producciones de la cola 'production'."""
from redis import Redis
from rq import Worker

from app.config import env
from app.db import init_db, session_scope
from app.models import Video


def main() -> None:
    init_db()
    with session_scope() as s:  # si el worker se reinició a mitad, liberar bloqueos
        s.query(Video).filter(Video.running.is_(True)).update({"running": False})
    Worker(["production"], connection=Redis.from_url(env().redis_url)).work(with_scheduler=False)


if __name__ == "__main__":
    main()
