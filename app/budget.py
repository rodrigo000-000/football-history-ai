"""Registro de costes y freno de presupuesto.

Antes de cada llamada de pago se llama a `ensure_budget(estimado)`. Si el gasto del día
o del mes más el estimado supera el límite configurado, se lanza BudgetExceeded, la
automatización se pausa y no se inicia ninguna generación nueva.
"""
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func

from app import settings_store
from app.config import env
from app.db import session_scope
from app.models import CostEntry


class BudgetExceeded(RuntimeError):
    pass


def _tz():
    return ZoneInfo(env().timezone)


def _period_start(kind: str) -> datetime:
    now = datetime.now(_tz())
    if kind == "day":
        start = datetime.combine(now.date(), time.min, tzinfo=_tz())
    else:
        start = datetime(now.year, now.month, 1, tzinfo=_tz())
    return start


def spent(kind: str) -> float:
    with session_scope() as s:
        total = (
            s.query(func.coalesce(func.sum(CostEntry.usd), 0.0))
            .filter(CostEntry.at >= _period_start(kind))
            .scalar()
        )
    return float(total or 0.0)


def spent_by_provider(days: int = 30) -> dict[str, float]:
    since = datetime.now(_tz()) - timedelta(days=days)
    with session_scope() as s:
        rows = (
            s.query(CostEntry.provider, func.sum(CostEntry.usd))
            .filter(CostEntry.at >= since)
            .group_by(CostEntry.provider)
            .all()
        )
    return {p: float(v or 0) for p, v in rows}


def record(provider: str, kind: str, usd: float, units: float = 0, video_id: int | None = None, detail: str = "") -> None:
    with session_scope() as s:
        s.add(CostEntry(provider=provider, kind=kind, usd=round(usd, 5), units=units, video_id=video_id, detail=detail[:2000]))


def ensure_budget(estimated_usd: float) -> None:
    """Límite 0 = no se permite ningún gasto (modo gratuito)."""
    if estimated_usd <= 0:
        return
    daily = float(settings_store.get("budget_daily_usd") or 0)
    monthly = float(settings_store.get("budget_monthly_usd") or 0)
    d, m = spent("day"), spent("month")
    if d + estimated_usd > daily:
        raise BudgetExceeded(f"Límite diario alcanzado: gastado {d:.2f} $ + estimado {estimated_usd:.2f} $ > {daily:.2f} $")
    if m + estimated_usd > monthly:
        settings_store.set_value("automation_enabled", False)
        raise BudgetExceeded(
            f"Límite mensual alcanzado: gastado {m:.2f} $ + estimado {estimated_usd:.2f} $ > {monthly:.2f} $. Automatización pausada."
        )


def estimate_video_cost() -> float:
    """Coste estimado de un vídeo completo con la configuración actual (USD)."""
    cfg = settings_store.get_all()
    prov = settings_store.video_provider()
    from app.providers.fal_video import pick_duration

    paid_llm = 1.4 if cfg["llm_provider"] == "anthropic" else 0.0
    paid_tts = cfg["price_tts_per_1k_chars"] if (cfg["tts_engines"] and cfg["tts_engines"][0] == "elevenlabs"
                                                 and cfg["elevenlabs_plan"] == "paid") else 0.0
    if cfg["visual_mode"] != "ai":
        return round(paid_llm + paid_tts, 2)

    seconds = float(cfg["target_duration_s"]) + 2
    clips = int(seconds // (cfg["clip_seconds"] - 0.3)) + 1
    per_clip = pick_duration(seconds / clips + 0.35, prov["allowed_durations"])
    video = clips * per_clip * prov["usd_per_second"] * 1.15  # 15 % de reintentos
    images = clips * cfg["price_image_usd"] * 1.15
    return round(video + images + paid_tts + paid_llm, 2)
