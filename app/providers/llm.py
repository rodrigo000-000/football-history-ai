"""Claude (API de Anthropic): búsqueda de casos, investigación con fuentes, guion,
verificación de hechos, plan de escenas y metadatos.

Patrón de dos pasos en las tareas con búsqueda web:
 1) llamada con web_search/web_fetch -> informe libre con URLs,
 2) llamada sin herramientas con salida estructurada (JSON Schema) -> datos validados.
"""
from __future__ import annotations

import json
from typing import Any

import anthropic

from app import budget, settings_store
from app.config import env

WEB_TOOLS = [
    {"type": "web_search_20260318", "name": "web_search", "max_uses": 8},
    {"type": "web_fetch_20260318", "name": "web_fetch", "max_uses": 6},
]

_client: anthropic.Anthropic | None = None


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(api_key=env().anthropic_api_key or None, max_retries=3, timeout=600)
    return _client


class LLMRefusal(RuntimeError):
    pass


def _record_cost(resp: Any, kind: str, video_id: int | None) -> None:
    cfg = settings_store.get_all()
    u = resp.usage
    inp = (getattr(u, "input_tokens", 0) or 0) + (getattr(u, "cache_creation_input_tokens", 0) or 0)
    cached = getattr(u, "cache_read_input_tokens", 0) or 0
    out = getattr(u, "output_tokens", 0) or 0
    searches = 0
    stu = getattr(u, "server_tool_use", None)
    if stu is not None:
        searches = getattr(stu, "web_search_requests", 0) or 0
    usd = (
        inp / 1e6 * cfg["price_llm_input_per_mtok"]
        + cached / 1e6 * cfg["price_llm_cache_read_per_mtok"]
        + out / 1e6 * cfg["price_llm_output_per_mtok"]
        + searches / 1000 * cfg["price_web_search_per_1k"]
    )
    budget.record(
        "anthropic", kind, usd, units=inp + cached + out, video_id=video_id,
        detail=f"model={resp.model} in={inp} cached={cached} out={out} searches={searches}",
    )


def _create(**kwargs: Any) -> Any:
    model = settings_store.get("llm_model")
    params = dict(
        model=model,
        output_config={**kwargs.pop("output_config", {}), "effort": settings_store.get("llm_effort")},
        **kwargs,
    )
    # Fallback de servidor ante rechazos de los clasificadores (solo modelos que lo admiten).
    if model in ("claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1", "claude-sonnet-5-5"):
        return client().beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params)
    return client().beta.messages.create(**params)


def _text(resp: Any) -> str:
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def _backend() -> str:
    return settings_store.get("llm_provider") or "gemini"


def run_with_web(system: str, prompt: str, kind: str, video_id: int | None, max_tokens: int = 16000) -> str:
    """Conversación con búsqueda web. Gemini (gratis) o Claude (de pago) según Ajustes."""
    if _backend() == "gemini":
        from app.providers import gemini

        return gemini.run_with_web(system, prompt, kind, video_id)
    budget.ensure_budget(0.6)
    messages: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
    texts: list[str] = []
    for _ in range(6):
        resp = _create(system=system, messages=messages, tools=WEB_TOOLS, max_tokens=max_tokens)
        _record_cost(resp, kind, video_id)
        if resp.stop_reason == "refusal":
            raise LLMRefusal(f"El modelo rechazó la tarea {kind}: {getattr(resp, 'stop_details', None)}")
        texts.append(_text(resp))
        if resp.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": resp.content})
            continue
        break
    return "\n".join(t for t in texts if t)


def structured(system: str, prompt: str, schema: dict, kind: str, video_id: int | None, max_tokens: int = 16000) -> dict:
    if _backend() == "gemini":
        from app.providers import gemini

        return gemini.structured(system, prompt, schema, kind, video_id)
    budget.ensure_budget(0.3)
    resp = _create(
        system=system,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        output_config={"format": {"type": "json_schema", "schema": schema}},
    )
    _record_cost(resp, kind, video_id)
    if resp.stop_reason == "refusal":
        raise LLMRefusal(f"El modelo rechazó la tarea {kind}")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError(f"Respuesta truncada en {kind}")
    return json.loads(_text(resp))


# ----------------------------------------------------------------------------- prompts

EDITORIAL_RULES = """
Normas editoriales OBLIGATORIAS del canal (documental de crímenes históricos):
- Solo hechos reales verificables en fuentes fiables (hemerotecas, archivos judiciales,
  enciclopedias, libros de historia, medios de referencia). Nunca inventes hechos, fechas,
  diálogos, citas, pruebas ni desenlaces. Si algo es dudoso o disputado, dilo o no lo uses.
- Sin contenido gráfico: no describas heridas, sangre, cadáveres ni la mecánica de un crimen.
  Céntrate en el contexto, la investigación, el impacto social y las consecuencias.
- No des instrucciones ni detalles operativos que permitan reproducir un delito.
- Respeta a las víctimas. No sensacionalismo engañoso.
- Evita casos cuyas víctimas o familiares directos sean personas privadas vivas expuestas
  por el vídeo, y casos con juicios abiertos o personas vivas no condenadas señaladas como culpables.
""".strip()

SCHEMA_CANDIDATES = {
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "country": {"type": "string"},
                    "year": {"type": "string"},
                    "category": {"type": "string"},
                    "why_interesting": {"type": "string"},
                    "source_urls": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "country", "year", "category", "why_interesting", "source_urls"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["candidates"],
    "additionalProperties": False,
}

CATEGORIES = [
    "asesinos históricos conocidos", "crímenes que conmocionaron al mundo", "misterios criminales",
    "desapariciones históricas", "investigaciones policiales famosas", "crímenes sin resolver",
    "casos criminales del siglo XX", "grandes investigaciones judiciales",
    "personajes criminales que marcaron la historia", "robos y fraudes históricos",
]


def propose_cases(category: str, exclude: list[str], n: int = 6) -> list[dict]:
    system = "Eres documentalista e investigador histórico para un canal de YouTube en español de España.\n" + EDITORIAL_RULES
    excl = "\n".join(f"- {e}" for e in exclude[-400:]) or "(ninguno)"
    report = run_with_web(
        system,
        f"Busca en la web {n} casos criminales HISTÓRICOS reales (anteriores a 2000, de cualquier país, "
        f"variando países y épocas) de la categoría «{category}» que sean intrigantes para un Short de 60 s "
        f"y estén bien documentados en al menos dos fuentes fiables independientes.\n"
        f"NO propongas ninguno de estos casos ya usados:\n{excl}\n"
        "Para cada caso da: nombre, país, año, categoría, por qué es interesante y las URLs de las fuentes.",
        "case_search", None,
    )
    data = structured(system, f"Extrae los casos de este informe al formato pedido. Informe:\n\n{report}",
                      SCHEMA_CANDIDATES, "case_struct", None, max_tokens=8000)
    return data["candidates"]


SCHEMA_DOSSIER = {
    "type": "object",
    "properties": {
        "case_name": {"type": "string"},
        "country": {"type": "string"},
        "period": {"type": "string"},
        "summary": {"type": "string"},
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "claim": {"type": "string"},
                    "sources": {"type": "array", "items": {"type": "string"}},
                    "independent_sources": {"type": "integer"},
                    "disputed": {"type": "boolean"},
                },
                "required": ["id", "claim", "sources", "independent_sources", "disputed"],
                "additionalProperties": False,
            },
        },
        "investigation": {"type": "string"},
        "outcome": {"type": "string"},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "visual_context": {"type": "string", "description": "época, lugares, vestuario, vehículos, arquitectura, clima"},
        "sensitivity": {"type": "string", "description": "riesgos: víctimas privadas vivas, casos abiertos, menores..."},
        "suitable": {"type": "boolean"},
        "unsuitable_reason": {"type": "string"},
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "url": {"type": "string"}, "publisher": {"type": "string"}},
                "required": ["title", "url", "publisher"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["case_name", "country", "period", "summary", "facts", "investigation", "outcome",
                 "open_questions", "visual_context", "sensitivity", "suitable", "unsuitable_reason", "sources"],
    "additionalProperties": False,
}


def research_case(case: dict, video_id: int) -> dict:
    system = "Eres investigador histórico riguroso. Contrastas cada dato en varias fuentes independientes.\n" + EDITORIAL_RULES
    report = run_with_web(
        system,
        f"Investiga a fondo el caso «{case['name']}» ({case.get('country','')}, {case.get('year','')}).\n"
        "Busca y lee al menos 3 fuentes fiables e independientes. Recoge: contexto y época, hechos "
        "principales en orden, cómo se investigó, desenlace y consecuencias, puntos sin resolver o "
        "disputados, y contexto visual de la época (lugares, ropa, vehículos, arquitectura).\n"
        "Para CADA dato indica qué URLs lo respaldan. Marca como disputado lo que las fuentes no coincidan.\n"
        "Evalúa si el caso es apto según las normas editoriales.",
        "research", video_id,
    )
    return structured(system, f"Convierte este informe de investigación al formato pedido, sin añadir nada que no esté en él. "
                              f"Numera los hechos F1, F2...\n\n{report}", SCHEMA_DOSSIER, "research_struct", video_id)


SCHEMA_SCRIPT = {
    "type": "object",
    "properties": {
        "hook": {"type": "string"},
        "context": {"type": "string"},
        "story": {"type": "string"},
        "investigation": {"type": "string"},
        "ending": {"type": "string"},
        "fact_ids_used": {"type": "array", "items": {"type": "string"}},
        "highlight_words": {"type": "array", "items": {"type": "string"},
                            "description": "5-10 palabras clave del texto a resaltar en los subtítulos"},
    },
    "required": ["hook", "context", "story", "investigation", "ending", "fact_ids_used", "highlight_words"],
    "additionalProperties": False,
}


def write_script(dossier: dict, min_words: int, max_words: int, feedback: str, video_id: int) -> dict:
    system = (
        "Eres guionista de documentales cortos de true crime histórico para YouTube Shorts, en español de España "
        "(castellano peninsular, sin latinoamericanismos).\n" + EDITORIAL_RULES
    )
    facts = "\n".join(f"{f['id']}: {f['claim']}" + (" [DISPUTADO]" if f["disputed"] else "")
                      for f in dossier["facts"] if f["independent_sources"] >= 1)
    prompt = f"""Escribe el guion de narración (voz en off) de un Short de 60 segundos sobre «{dossier['case_name']}».

Usa EXCLUSIVAMENTE estos hechos verificados (no añadas ninguno que no esté aquí):
{facts}

Investigación: {dossier['investigation']}
Desenlace: {dossier['outcome']}
Preguntas abiertas: {'; '.join(dossier['open_questions'])}

Estructura y extensión TOTAL entre {min_words} y {max_words} palabras:
1. hook (0-5 s): una frase que despierte curiosidad. Prohibido empezar con saludos o «hoy vamos a hablar de».
   Ejemplos de tono: «Este caso permaneció sin resolver durante décadas...», «Lo que descubrieron los investigadores cambió toda la investigación...»
2. context (5-15 s): caso, lugar y época.
3. story (15-40 s): acontecimientos principales, sin detalles gráficos.
4. investigation (40-52 s): cómo se investigó y qué se descubrió.
5. ending (52-60 s): desenlace, consecuencias o una pregunta que deje pensando.

Frases cortas, ritmo narrativo, para ser leídas en voz alta. Los hechos disputados se presentan como tales
(«según algunas versiones...»). Números y fechas escritos como se pronuncian si ayuda a la locución.
Indica en fact_ids_used los IDs de los hechos usados.
{('CORRIGE estos problemas del intento anterior: ' + feedback) if feedback else ''}"""
    return structured(system, prompt, SCHEMA_SCRIPT, "script", video_id, max_tokens=6000)


SCHEMA_FACTCHECK = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["supported", "unsupported", "contradicted", "disputed_but_framed"]},
                    "sources": {"type": "array", "items": {"type": "string"}},
                    "note": {"type": "string"},
                },
                "required": ["text", "verdict", "sources", "note"],
                "additionalProperties": False,
            },
        },
        "graphic_content": {"type": "boolean"},
        "misleading": {"type": "boolean"},
        "passed": {"type": "boolean"},
        "feedback": {"type": "string"},
    },
    "required": ["claims", "graphic_content", "misleading", "passed", "feedback"],
    "additionalProperties": False,
}


def fact_check(full_text: str, dossier: dict, video_id: int) -> dict:
    system = ("Eres verificador de datos independiente y escéptico. No confías en el guionista: compruebas cada "
              "afirmación en la web con fuentes fiables.\n" + EDITORIAL_RULES)
    srcs = "\n".join(s["url"] for s in dossier["sources"])
    report = run_with_web(
        system,
        f"Verifica este guion afirmación por afirmación. Fuentes del investigador (puedes usarlas, pero busca "
        f"también otras independientes):\n{srcs}\n\nGUION:\n{full_text}\n\n"
        "Para cada afirmación factual: ¿está respaldada, sin respaldo, contradicha, o es disputada y el guion lo "
        "presenta como tal? Indica URLs. Señala también si hay contenido gráfico o algo engañoso.",
        "factcheck", video_id,
    )
    data = structured(
        system,
        "Convierte este informe de verificación al formato pedido. passed=true SOLO si todas las afirmaciones son "
        "supported o disputed_but_framed, no hay contenido gráfico y nada es engañoso. En feedback explica qué "
        f"cambiar si no pasa.\n\n{report}",
        SCHEMA_FACTCHECK, "factcheck_struct", video_id,
    )
    # Regla dura en código, por si el modelo marcara passed de forma incoherente
    bad = [c for c in data["claims"] if c["verdict"] in ("unsupported", "contradicted")]
    data["passed"] = bool(data["passed"] and not bad and not data["graphic_content"] and not data["misleading"])
    return data


SCHEMA_SCENES = {
    "type": "object",
    "properties": {
        "character_bible": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "section": {"type": "string", "enum": ["hook", "context", "story", "investigation", "ending"]},
                    "narration_excerpt": {"type": "string"},
                    "image_prompt": {"type": "string"},
                    "motion_prompt": {"type": "string"},
                    "sfx": {"type": "string"},
                    "stock_queries": {"type": "array", "items": {"type": "string"}},
                    "caption": {"type": "string"},
                },
                "required": ["section", "narration_excerpt", "image_prompt", "motion_prompt", "sfx",
                             "stock_queries", "caption"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["character_bible", "scenes"],
    "additionalProperties": False,
}


def plan_scenes(script: dict, dossier: dict, n_scenes: int, style: str, sfx_options: list[str], video_id: int) -> dict:
    system = "You are a director of photography for cinematic historical true-crime documentary reenactments for vertical 9:16 video."
    prompt = f"""Plan exactly {n_scenes} consecutive shots (≈{settings_store.get('clip_seconds')} s each) covering this narration in order.

NARRATION (Spanish):
HOOK: {script['hook']}
CONTEXT: {script['context']}
STORY: {script['story']}
INVESTIGATION: {script['investigation']}
ENDING: {script['ending']}

Historical/visual context: {dossier['visual_context']}
Country/period: {dossier['country']}, {dossier['period']}
Global visual style (append to every image prompt): {style}

Rules:
- character_bible: fixed English descriptions of 1-3 recurring ANONYMOUS characters (e.g. "the detective: man in his 40s,
  grey 1940s overcoat, fedora...") reused word-for-word in every prompt where they appear, for continuity.
- Real people (victims, suspects, investigators) are NEVER depicted with an identifiable likeness: show them from behind,
  in silhouette, out of focus, hands only or faces in shadow. Never write a real person's name in a prompt.
- NO violence, blood, bodies, wounds, weapons in use, crime mechanics, or children in danger. Suggest, don't show:
  evidence boards, documents, empty rooms, rainy streets, newspapers, courtrooms, police archives.
- No text, letters, newspapers headlines or logos readable in the frame (AI text is garbled).
- image_prompt (English): the FIRST FRAME as a vertical 9:16 photographic still: subject, setting, period detail, lighting, lens.
- motion_prompt (English): REAL motion over the shot: what characters do (walk, turn, open a door, examine papers, rain falls,
  car drives) + ONE camera move (slow dolly in, lateral tracking, pan, crane down, rack focus, handheld follow).
- First shot must be visually striking (hook). Vary shot sizes (wide, medium, close-up) and camera moves.
- sfx: one of {sfx_options} or "" (none).
- stock_queries: 3 short English search queries for FREE STOCK VIDEO libraries (Pexels/Pixabay), from specific to
  generic, describing real footage that would illustrate the shot WITHOUT anachronisms visible: favour timeless
  subjects (rain on window, dark alley at night, old typewriter close-up, hands flipping old documents, candle flame,
  vintage car headlights, fog over river, empty corridor, police lights blur, courtroom gavel, clock ticking,
  silhouette walking, old photographs, magnifying glass, map close-up). 1-4 words each. Never names of real people.
- caption: optional on-screen text (Spanish, max 4 words, UPPERCASE) only for key place/date beats,
  e.g. "LONDRES, 1888" or "34 AÑOS DESPUÉS"; otherwise "". Use at most 4 captions in the whole video.
"""
    return structured(system, prompt, SCHEMA_SCENES, "scene_plan", video_id, max_tokens=12000)


SCHEMA_META = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "hashtags": {"type": "array", "items": {"type": "string"}},
        "tags": {"type": "array", "items": {"type": "string"}},
        "thumbnail_text": {"type": "string"},
        "title_is_accurate": {"type": "boolean"},
    },
    "required": ["title", "description", "hashtags", "tags", "thumbnail_text", "title_is_accurate"],
    "additionalProperties": False,
}


def make_metadata(script_text: str, dossier: dict, tagline: str, video_id: int) -> dict:
    system = "Eres responsable de SEO de YouTube para un canal documental de crímenes históricos en español de España.\n" + EDITORIAL_RULES
    prompt = f"""Genera los metadatos de un YouTube Short sobre «{dossier['case_name']}» ({dossier['country']}, {dossier['period']}).
Guion: {script_text}

- title: máximo 70 caracteres, intrigante pero FIEL al contenido (nada de clickbait engañoso, ni «imágenes reales»,
  ni afirmar cosas que el vídeo no cuenta). Sin emojis excesivos.
- description: 2-3 frases de resumen + línea en blanco + la línea exacta
  «⚠️ Recreación ilustrativa generada con IA. Las imágenes no son de los hechos reales.» + línea en blanco +
  «Fuentes:» seguido de la lista de fuentes (título – URL) + al final los hashtags. Firma del canal: {tagline}
- hashtags: 3-5, incluyendo #Shorts y #TrueCrime.
- tags: 8-15 etiquetas útiles en español.
- thumbnail_text: 2-4 palabras en mayúsculas para la portada.
- title_is_accurate: tu evaluación honesta de si el título es fiel al guion.
Fuentes disponibles: {json.dumps(dossier['sources'], ensure_ascii=False)}"""
    return structured(system, prompt, SCHEMA_META, "metadata", video_id, max_tokens=4000)


def ping() -> str:
    if _backend() == "gemini":
        from app.providers import gemini

        return gemini.ping()
    m = client().models.retrieve(settings_store.get("llm_model"))
    return f"OK · {m.id}"
