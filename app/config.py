"""Configuración de infraestructura leída SOLO de variables de entorno.

Los secretos nunca se guardan en el código ni en la base de datos en claro.
La configuración editable desde el panel (vídeos/día, voz, presupuesto...) vive en
la tabla `settings` (ver app/settings_store.py).
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Env(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    admin_user: str = "admin"
    admin_password: str = ""
    secret_key: str = ""
    public_base_url: str = "http://localhost:8000"
    timezone: str = "Europe/Madrid"
    contact_email: str = ""
    channel_name: str = "Expedientes Olvidados"

    database_url: str = "sqlite:///./data/hca.db"
    redis_url: str = "redis://localhost:6379/0"
    data_dir: Path = Path("./data")

    gemini_api_key: str = ""
    pexels_api_key: str = ""
    pixabay_api_key: str = ""
    anthropic_api_key: str = ""
    elevenlabs_api_key: str = ""
    fal_key: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""

    @property
    def media_dir(self) -> Path:
        p = self.data_dir / "media"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def assets_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent / "assets"

    @property
    def library_dir(self) -> Path:
        """Música y efectos generados/licenciados, persistentes entre vídeos."""
        p = self.data_dir / "library"
        (p / "music").mkdir(parents=True, exist_ok=True)
        (p / "sfx").mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def env() -> Env:
    e = Env()
    e.data_dir.mkdir(parents=True, exist_ok=True)
    return e
