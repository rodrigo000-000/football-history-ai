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


def activar() -> None:
    global _activado
    for nombre in SUSTITUCIONES_LLM:
        if not hasattr(llm, nombre):
            raise RuntimeError(f"El motor ya no tiene llm.{nombre}: revisa fha/instalar.py antes de actualizarlo")
        setattr(llm, nombre, getattr(contenido, nombre))
    for mod in (gemini, stock):
        if not hasattr(mod, "WIKI_UA"):
            raise RuntimeError(f"El motor ya no tiene {mod.__name__}.WIKI_UA")
    gemini.WIKI_UA = (f"FootballHistoryAI/1.0 ({WIKI_CONTACTO}; investigacion historica, 1 peticion/s) "
                      f"python-requests/{gemini.requests.__version__}")
    stock.WIKI_UA = {"User-Agent": f"FootballHistoryAI/1.0 ({WIKI_CONTACTO}; videos historicos, 1 peticion/s) python-requests"}
    settings_store.DEFAULTS.update(AJUSTES_CANAL)
    _activado = True
