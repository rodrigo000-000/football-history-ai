"""Activa el contenido de FOOTBALL HISTORY AI sobre el motor compartido.

Sustituye, SOLO dentro del proceso que lo llama, las funciones editoriales del motor por las del canal de
fútbol. No escribe ningún archivo de app/ y no afecta a ningún otro proceso ni al canal 1, que se ejecuta
en otro repositorio. Si una versión futura del motor cambia los nombres esperados, falla en el acto.
"""
from __future__ import annotations

from app import settings_store
from app.providers import gemini, llm, stock
from fha import contenido

WIKI_CONTACTO = "https://github.com/rodrigo000-000/football-history-ai"

SUSTITUCIONES_LLM = ("EDITORIAL_RULES", "CATEGORIES", "propose_cases", "research_case", "write_script",
                     "fact_check", "plan_scenes", "make_metadata")

AJUSTES_CANAL = {
    "visual_style": (
        "cinematic football documentary, dramatic stadium floodlights, deep pitch green and gold grade, "
        "high contrast, light film grain, shallow depth of field, epic sports atmosphere"
    ),
    "youtube_category_id": "17",  # Deportes
}

_activado = False


def _retry_rapido(fn, attempts: int = 6):
    """Reintentos de Gemini pensados para la saturación (503) del nivel gratuito.

    El motor espera hasta 1 minuto por reintento cuando un modelo está saturado. Aquí, tras un único
    reintento corto, se devuelve el error para que el motor pase al siguiente modelo gratuito de su lista.
    Los 429 por minuto siguen esperando; los 429 diarios o sin cuota se devuelven en el acto, como en el motor.
    """
    import time

    from google.genai import errors

    delay = 15
    for i in range(attempts):
        try:
            return fn()
        except errors.APIError as exc:
            code = getattr(exc, "code", 0)
            msg = str(exc)
            if code == 429 and ("limit: 0" in msg or "per day" in msg.lower() or "PerDay" in msg):
                raise
            if code == 429 and i < attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if code in (500, 502, 503, 504) and i == 0:
                time.sleep(5)
                continue
            raise


def activar() -> None:
    global _activado
    for nombre in SUSTITUCIONES_LLM:
        if not hasattr(llm, nombre):
            raise RuntimeError(f"El motor ya no tiene llm.{nombre}: revisa fha/instalar.py antes de actualizarlo")
        setattr(llm, nombre, getattr(contenido, nombre))
    if not hasattr(gemini, "_retry"):
        raise RuntimeError("El motor ya no tiene gemini._retry")
    gemini._retry = _retry_rapido
    for mod in (gemini, stock):
        if not hasattr(mod, "WIKI_UA"):
            raise RuntimeError(f"El motor ya no tiene {mod.__name__}.WIKI_UA")
    gemini.WIKI_UA = (f"FootballHistoryAI/1.0 ({WIKI_CONTACTO}; investigacion historica, 1 peticion/s) "
                      f"python-requests/{gemini.requests.__version__}")
    stock.WIKI_UA = {"User-Agent": f"FootballHistoryAI/1.0 ({WIKI_CONTACTO}; videos historicos, 1 peticion/s) python-requests"}
    settings_store.DEFAULTS.update(AJUSTES_CANAL)
    _activado = True
