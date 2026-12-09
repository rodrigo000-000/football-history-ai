"""Configuración editable desde el panel, con valores por defecto razonables.

Los precios unitarios se usan para registrar el coste de cada llamada. Son precios
de lista consultados el 9-dic-2026; revísalos en el panel si el proveedor los cambia.
"""
import copy
from typing import Any

from app.db import session_scope
from app.models import Setting

# Proveedores de vídeo (imagen -> vídeo en fal.ai). `params` se envía tal cual;
# {prompt}, {image_url} y {duration} se sustituyen en tiempo de ejecución.
VIDEO_PROVIDERS: dict[str, dict[str, Any]] = {
    "kling_25_turbo_pro": {
        "label": "Kling 2.5 Turbo Pro (equilibrado, recomendado)",
        "endpoint": "fal-ai/kling-video/v2.5-turbo/pro/image-to-video",
        "usd_per_second": 0.07,
        "allowed_durations": [5, 10],
        "params": {
            "prompt": "{prompt}",
            "image_url": "{image_url}",
            "duration": "{duration_str}",
            "negative_prompt": "blur, distortion, low quality, gore, blood, weapons, violence, text, watermark",
            "cfg_scale": 0.5,
        },
    },
    "minimax_h3_max": {
        "label": "MiniMax Hailuo H3 Max (económico)",
        "endpoint": "minimax/h3-max/image-to-video",
        "usd_per_second": 0.03,
        "allowed_durations": [5, 6],
        "params": {
            "prompt": "{prompt}",
            "image_url": "{image_url}",
            "duration": "{duration_num}",
            "resolution": "1080P",
            "prompt_expansion_mode": "disabled",
        },
    },
    "kling_3_pro": {
        "label": "Kling 3 Pro (máxima calidad)",
        "endpoint": "fal-ai/kling-video/v3/pro/image-to-video",
        "usd_per_second": 0.14,
        "allowed_durations": [5, 10],
        "params": {
            "prompt": "{prompt}",
            "image_url": "{image_url}",
            "duration": "{duration_str}",
            "negative_prompt": "blur, distortion, low quality, gore, blood, weapons, violence, text, watermark",
        },
    },
}

DEFAULTS: dict[str, Any] = {
    # ---- Modo de coste: por defecto TODO GRATIS ----
    "llm_provider": "gemini",  # gemini (gratis) | anthropic (de pago)
    "gemini_model": "gemini-3.5-flash-lite",
    "gemini_search_model": "gemini-3.5-flash-lite",
    "gemini_google_search": False,  # la búsqueda de Google ya no es gratis para cuentas nuevas: se usa Wikipedia
    "tts_engines": ["edge", "piper"],  # orden de preferencia; añade "elevenlabs" si quieres
    "edge_voice": "es-ES-AlvaroNeural",
    "edge_rate": "-4%",
    "edge_pitch": "-6Hz",
    "piper_voice": "es_ES-davefx-medium",
    "piper_length_scale": 1.05,
    "elevenlabs_plan": "free",  # free (no comercial, cita elevenlabs.io en el título) | paid
    "visual_mode": "stock",  # stock (Pexels/Pixabay gratis) | ai (fal.ai, de pago)
    "audio_source": "free",  # free (música generada por código + tus pistas) | elevenlabs (de pago)
    "automation_enabled": False,
    "require_manual_approval": True,  # recomendable las 2 primeras semanas
    "videos_per_day": 1,
    "publish_times": ["19:00"],
    "buffer_days": 2,  # cuántos días de vídeos listos mantener por adelantado
    "max_parallel_productions": 1,
    "budget_daily_usd": 0.0,
    "budget_monthly_usd": 0.0,
    "target_duration_s": 60,
    "script_min_words": 120,
    "script_max_words": 150,
    # Anthropic
    "llm_model": "claude-opus-5-5",
    "llm_effort": "high",
    "price_llm_input_per_mtok": 4.0,
    "price_llm_output_per_mtok": 20.0,
    "price_llm_cache_read_per_mtok": 0.20,
    "price_web_search_per_1k": 10.0,
    # ElevenLabs
    "elevenlabs_voice_id": "",
    "elevenlabs_model_id": "eleven_multilingual_v2",
    "elevenlabs_stability": 0.45,
    "elevenlabs_similarity": 0.8,
    "elevenlabs_style": 0.25,
    "elevenlabs_speed": 1.0,
    "price_tts_per_1k_chars": 0.08,
    "sfx_enabled": True,
    "music_volume_db": -20,
    # Vídeo
    "video_provider": "kling_25_turbo_pro",
    "video_providers": VIDEO_PROVIDERS,
    "clip_seconds": 5,
    "image_endpoint": "fal-ai/flux-2-pro",
    "price_image_usd": 0.03,
    "visual_style": (
        "cinematic true-crime documentary reenactment, 35mm film look, moody low-key lighting, "
        "desaturated teal and amber grade, light film grain, shallow depth of field, "
        "historically accurate costumes, props and architecture"
    ),
    # YouTube
    "youtube_category_id": "27",  # Educación
    "youtube_default_tags": ["Expedientes Olvidados", "true crime", "crímenes históricos", "misterio", "historia", "documental"],
    "youtube_privacy_when_scheduled": "private",  # requisito de YouTube para publishAt
    "channel_tagline": "Expedientes Olvidados · Crímenes históricos reales en 60 segundos.",
}


def get(key: str) -> Any:
    with session_scope() as s:
        row = s.get(Setting, key)
        if row is not None:
            return row.value
    return copy.deepcopy(DEFAULTS.get(key))


def get_all() -> dict[str, Any]:
    data = copy.deepcopy(DEFAULTS)
    with session_scope() as s:
        for row in s.query(Setting).all():
            data[row.key] = row.value
    return data


def set_value(key: str, value: Any) -> None:
    with session_scope() as s:
        row = s.get(Setting, key)
        if row is None:
            s.add(Setting(key=key, value=value))
        else:
            row.value = value


def video_provider() -> dict[str, Any]:
    providers = get("video_providers") or VIDEO_PROVIDERS
    key = get("video_provider")
    prov = providers.get(key) or VIDEO_PROVIDERS["kling_25_turbo_pro"]
    return {"key": key, **prov}
