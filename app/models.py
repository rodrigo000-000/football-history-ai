from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Case(Base):
    """Caso histórico. `slug` normalizado garantiza que no se repite."""

    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    country: Mapped[str] = mapped_column(String(100), default="")
    year: Mapped[str] = mapped_column(String(50), default="")
    category: Mapped[str] = mapped_column(String(100), default="")
    # used | rejected (no superó verificación) | candidate
    status: Mapped[str] = mapped_column(String(30), default="candidate")
    dossier: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reject_reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# Estados de un vídeo, en orden de pipeline
VIDEO_STEPS = [
    "case_selected",
    "researched",
    "scripted",
    "fact_checked",
    "voiced",
    "scenes_planned",
    "keyframes_done",
    "clips_done",
    "assembled",
    "qc_passed",
    "metadata_done",
]
# Estados terminales / de publicación
VIDEO_FINAL = ["ready", "awaiting_approval", "scheduled", "published", "failed", "discarded"]


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    case: Mapped[Case | None] = relationship()
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)
    running: Mapped[bool] = mapped_column(Boolean, default=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")

    script: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    fact_check: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    voice: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # path, duración, palabras
    scene_plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    qc_report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metadata_: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)

    final_path: Mapped[str] = mapped_column(String(500), default="")
    thumbnail_path: Mapped[str] = mapped_column(String(500), default="")
    duration_s: Mapped[float] = mapped_column(Float, default=0)

    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    youtube_id: Mapped[str] = mapped_column(String(50), default="")
    youtube_url: Mapped[str] = mapped_column(String(200), default="")
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Scene(Base):
    __tablename__ = "scenes"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    section: Mapped[str] = mapped_column(String(30), default="")
    start_s: Mapped[float] = mapped_column(Float, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=5)
    image_prompt: Mapped[str] = mapped_column(Text, default="")
    motion_prompt: Mapped[str] = mapped_column(Text, default="")
    sfx: Mapped[str] = mapped_column(String(60), default="")
    caption: Mapped[str] = mapped_column(String(120), default="")
    stock_queries: Mapped[list | None] = mapped_column(JSON, nullable=True)
    stock_info: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    keyframe_url: Mapped[str] = mapped_column(String(1000), default="")
    keyframe_path: Mapped[str] = mapped_column(String(500), default="")
    clip_url: Mapped[str] = mapped_column(String(1000), default="")
    clip_path: Mapped[str] = mapped_column(String(500), default="")
    provider: Mapped[str] = mapped_column(String(100), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)


class CostEntry(Base):
    """Cada llamada de pago queda registrada aquí (base del control de presupuesto)."""

    __tablename__ = "costs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    provider: Mapped[str] = mapped_column(String(40), index=True)  # anthropic|elevenlabs|fal
    kind: Mapped[str] = mapped_column(String(60))  # research|tts|keyframe|clip|...
    units: Mapped[float] = mapped_column(Float, default=0)  # tokens, caracteres, segundos...
    usd: Mapped[float] = mapped_column(Float, default=0)
    video_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    detail: Mapped[str] = mapped_column(Text, default="")


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict | list | str | int | float | bool | None] = mapped_column(JSON)


class LogEntry(Base):
    __tablename__ = "logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    level: Mapped[str] = mapped_column(String(10), default="info", index=True)
    video_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    step: Mapped[str] = mapped_column(String(60), default="")
    message: Mapped[str] = mapped_column(Text)


class OAuthToken(Base):
    __tablename__ = "oauth_tokens"
    provider: Mapped[str] = mapped_column(String(40), primary_key=True)
    encrypted: Mapped[str] = mapped_column(Text)  # JSON de credenciales cifrado con Fernet
    channel_id: Mapped[str] = mapped_column(String(100), default="")
    channel_title: Mapped[str] = mapped_column(String(300), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ChannelStat(Base):
    __tablename__ = "channel_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    subscribers: Mapped[int] = mapped_column(Integer, default=0)
    views: Mapped[int] = mapped_column(Integer, default=0)
    videos: Mapped[int] = mapped_column(Integer, default=0)


class StockAsset(Base):
    """Clips de archivo descargados (Pexels/Pixabay) con su licencia, para créditos y no repetir."""

    __tablename__ = "stock_assets"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))  # pexels | pixabay
    source_id: Mapped[str] = mapped_column(String(50), index=True)
    page_url: Mapped[str] = mapped_column(String(500), default="")
    author: Mapped[str] = mapped_column(String(200), default="")
    author_url: Mapped[str] = mapped_column(String(500), default="")
    license: Mapped[str] = mapped_column(String(100), default="")
    query: Mapped[str] = mapped_column(String(300), default="")
    video_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
