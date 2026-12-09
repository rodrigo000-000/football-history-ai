"""Contenido editorial de FOOTBALL HISTORY AI: temas, investigación, guion, verificación y metadatos.

Usa las funciones genéricas del motor (llm.run_with_web, llm.structured y sus esquemas) sin modificarlas.
Los esquemas de salida son los del motor para que el resto del proceso (voz, montaje, subida) funcione igual.
Las claves del guion se mantienen: hook=gancho, context=contexto, story=desarrollo,
investigation=MOMENTO CLAVE, ending=desenlace o consecuencia.
"""
from __future__ import annotations

import json

from app import settings_store
from app.providers import llm

EDITORIAL_RULES = """
Normas editoriales OBLIGATORIAS del canal FOOTBALL HISTORY AI (documentales cortos de historia del fútbol):
- Solo hechos reales verificables en fuentes fiables (enciclopedias, hemerotecas deportivas, federaciones,
  clubes, libros de historia del deporte). Nunca inventes fechas, resultados, goleadores, minutos, alineaciones,
  estadísticas, fichajes, cifras de traspaso, asistencias de público ni citas. Si un dato no está en las fuentes,
  no lo uses. Si las fuentes no coinciden, preséntalo como disputado o no lo uses.
- Nada de citas textuales atribuidas a personas reales salvo que aparezcan literalmente en las fuentes.
- Polémicas arbitrales y escándalos: expón los hechos documentados y las versiones enfrentadas, sin acusar
  de delitos a personas vivas que no hayan sido condenadas.
- Respeto a jugadores, aficiones y países. Sin burlas, sin insultos, sin rivalidades presentadas con odio.
- Historias de cualquier país y época: no te limites a España ni a Europa.
- Acontecimientos históricos (anteriores a 2021), no noticias de actualidad ni competiciones en curso.
""".strip()

CATEGORIES = [
    "leyendas del fútbol", "historias desconocidas de futbolistas", "partidos históricos",
    "remontadas legendarias", "finales inolvidables", "historia de los Mundiales",
    "selecciones históricas", "grandes clubes y sus orígenes", "rivalidades históricas",
    "entrenadores legendarios", "fichajes históricos", "estadios míticos",
    "historias del fútbol español", "historia del fútbol internacional (África, Asia, América, Oceanía)",
    "polémicas arbitrales", "árbitros históricos", "evolución de las reglas del fútbol",
    "momentos que cambiaron el fútbol",
]

HOOK_EJEMPLOS = (
    "«Nadie esperaba que este jugador terminara convirtiéndose en una leyenda». "
    "«Esta final cambió para siempre la historia del fútbol». "
    "«El gol que todavía hoy sigue siendo recordado por millones de personas»."
)


def propose_cases(category: str, exclude: list[str], n: int = 6) -> list[dict]:
    system = "Eres documentalista e historiador del fútbol para un canal de YouTube en español de España.\n" + EDITORIAL_RULES
    excl = "\n".join(f"- {e}" for e in exclude[-400:]) or "(ninguna)"
    report = llm.run_with_web(
        system,
        f"Busca {n} historias REALES de la historia del fútbol (anteriores a 2021, variando países, continentes y "
        f"épocas) de la categoría «{category}» que sean sorprendentes para un Short de 60 s y estén bien "
        f"documentadas en al menos dos fuentes fiables independientes.\n"
        f"NO propongas ninguna de estas historias ya usadas (ni la misma historia con otro nombre):\n{excl}\n"
        "Para cada una da: nombre corto y concreto de la historia (p. ej. «Final del Mundial de 1950 (Maracanazo)»), "
        "país, año, categoría, por qué es interesante y las URLs de las fuentes.",
        "case_search", None,
    )
    data = llm.structured(system, f"Extrae las historias de este informe al formato pedido. Informe:\n\n{report}",
                          llm.SCHEMA_CANDIDATES, "case_struct", None, max_tokens=8000)
    return data["candidates"]


def research_case(case: dict, video_id: int) -> dict:
    system = ("Eres historiador del fútbol riguroso. Contrastas cada fecha, resultado, nombre y cifra en varias "
              "fuentes independientes.\n" + EDITORIAL_RULES)
    report = llm.run_with_web(
        system,
        f"Investiga a fondo la historia «{case['name']}» ({case.get('country', '')}, {case.get('year', '')}).\n"
        "Lee al menos 3 fuentes fiables e independientes. Recoge: contexto histórico y deportivo, protagonistas "
        "(jugadores, entrenadores, árbitros, clubes, selecciones), desarrollo en orden, el momento clave (gol, jugada, "
        "decisión, fichaje...), resultado exacto, fecha y estadio cuando existan, y consecuencias o legado. "
        "Recoge también el contexto visual: tipo de estadio, época, equipaciones, ambiente, ciudad.\n"
        "Extrae entre 12 y 20 datos concretos y comprobables (fechas, resultados, nombres, lugares, cifras), "
        "uno por línea. Para CADA dato indica TODAS las URLs de los documentos que lo contienen: cada edición de "
        "Wikipedia en otro idioma cuenta como fuente independiente, así que revisa todas. "
        "Marca como disputado lo que las fuentes no coincidan.\n"
        "Evalúa si la historia es apta según las normas editoriales.\n"
        "En el formato final: 'investigation' = el momento clave de la historia; 'outcome' = desenlace y legado; "
        "'sensitivity' = riesgos (acusaciones a personas vivas, datos disputados).",
        "research", video_id,
    )
    return llm.structured(system, "Convierte este informe de investigación al formato pedido, sin añadir nada que no "
                                  "esté en él. Numera los hechos F1, F2... Conserva TODOS los datos del informe y, en "
                                  "cada uno, todas sus URLs; independent_sources = número de URLs distintas que lo "
                                  f"respaldan.\n\n{report}",
                          llm.SCHEMA_DOSSIER, "research_struct", video_id)


def write_script(dossier: dict, min_words: int, max_words: int, feedback: str, video_id: int) -> dict:
    system = ("Eres guionista de documentales deportivos cortos para YouTube Shorts, en español de España "
              "(castellano peninsular, sin latinoamericanismos). Tono épico y documental, adaptado a la historia: "
              "emoción en las gestas, sobriedad en las tragedias, intriga en las polémicas.\n" + EDITORIAL_RULES)
    facts = "\n".join(f"{f['id']}: {f['claim']}" + (" [DISPUTADO]" if f["disputed"] else "")
                      for f in dossier["facts"] if f["independent_sources"] >= 1)
    prompt = f"""Escribe el guion de narración (voz en off masculina) de un Short de 60 segundos sobre «{dossier['case_name']}».

Usa EXCLUSIVAMENTE estos hechos verificados (no añadas ningún dato, cifra, resultado ni nombre que no esté aquí):
{facts}

Momento clave: {dossier['investigation']}
Desenlace y legado: {dossier['outcome']}
Puntos disputados: {'; '.join(dossier['open_questions'])}

Estructura y extensión TOTAL entre {min_words} y {max_words} palabras:
1. hook (0-5 s): gancho inicial impactante. Prohibido empezar con saludos o «hoy vamos a hablar de».
   Ejemplos de tono: {HOOK_EJEMPLOS}
2. context (5-15 s): contexto histórico: época, lugar, competición, protagonistas.
3. story (15-40 s): desarrollo de la historia, con ritmo creciente.
4. investigation (40-52 s): EL MOMENTO MÁS IMPORTANTE (el gol, la jugada, la decisión, el instante decisivo).
5. ending (52-60 s): desenlace o consecuencia y por qué se recuerda todavía.

Frases cortas y dinámicas, para leer en voz alta. Los datos disputados se presentan como tales
(«según algunas crónicas...»). Resultados, años y cifras escritos como se pronuncian si ayuda a la locución.
Indica en fact_ids_used los IDs de los hechos usados y en highlight_words 5-10 palabras clave (nombres, años, resultados).
{('CORRIGE estos problemas del intento anterior: ' + feedback) if feedback else ''}"""
    return llm.structured(system, prompt, llm.SCHEMA_SCRIPT, "script", video_id, max_tokens=6000)


def fact_check(full_text: str, dossier: dict, video_id: int) -> dict:
    system = ("Eres verificador de datos deportivos independiente y escéptico. No confías en el guionista: "
              "compruebas cada fecha, resultado, nombre, cifra y estadística con fuentes fiables.\n" + EDITORIAL_RULES)
    srcs = "\n".join(s["url"] for s in dossier["sources"])
    report = llm.run_with_web(
        system,
        f"Verifica este guion afirmación por afirmación. Fuentes del investigador (úsalas y busca también otras "
        f"independientes):\n{srcs}\n\nGUION:\n{full_text}\n\n"
        "Para cada afirmación factual (fechas, resultados, goleadores, minutos, cifras, récords, títulos): ¿está "
        "respaldada, sin respaldo, contradicha, o es disputada y el guion lo presenta como tal? Indica URLs. "
        "Señala también si algo es engañoso o exagerado (p. ej. «el mejor de la historia» presentado como hecho).",
        "factcheck", video_id,
    )
    data = llm.structured(
        system,
        "Convierte este informe de verificación al formato pedido. passed=true SOLO si todas las afirmaciones son "
        "supported o disputed_but_framed, no hay contenido gráfico y nada es engañoso. En feedback explica qué "
        f"cambiar si no pasa.\n\n{report}",
        llm.SCHEMA_FACTCHECK, "factcheck_struct", video_id,
    )
    bad = [c for c in data["claims"] if c["verdict"] in ("unsupported", "contradicted")]
    data["passed"] = bool(data["passed"] and not bad and not data["graphic_content"] and not data["misleading"])
    return data


def plan_scenes(script: dict, dossier: dict, n_scenes: int, style: str, sfx_options: list[str], video_id: int) -> dict:
    system = ("You are the editor of a dynamic, cinematic football history documentary for vertical 9:16 video, "
              "cutting free licensed stock and archive footage.")
    prompt = f"""Plan exactly {n_scenes} consecutive shots (≈{settings_store.get('clip_seconds')} s each) covering this narration in order.

NARRATION (Spanish):
HOOK: {script['hook']}
CONTEXT: {script['context']}
STORY: {script['story']}
KEY MOMENT: {script['investigation']}
ENDING: {script['ending']}

Visual context: {dossier['visual_context']}
Country/period: {dossier['country']}, {dossier['period']}
Global visual style (append to every image prompt): {style}

Rules:
- character_bible: "" unless anonymous recurring figures help (e.g. "a fan in a scarf"). Never real players.
- Real people (players, coaches, referees) are NEVER depicted or named in prompts or queries. Generic footage must
  never be presented as the real match: it illustrates the atmosphere.
- No broadcast footage, no club crests, no logos, no readable text in frame.
- image_prompt (English): the first frame as a vertical 9:16 photographic still (only used if AI mode is enabled).
- motion_prompt (English): real motion in the shot + ONE camera move.
- The first shot must be visually striking (hook). Fast rhythm: vary wide, medium and close-up shots.
- sfx: one of {sfx_options} or "" (none).
- stock_queries: 3 short English queries (1-4 words) for FREE STOCK VIDEO (Pixabay, Wikimedia Commons), from
  specific to generic, showing REAL MOTION: stadium crowd cheering, football stadium aerial, fans celebrating,
  soccer ball kick, ball hitting net, players running pitch, football boots grass, stadium floodlights night,
  trophy close up, confetti celebration, locker room, tunnel to pitch, referee whistle, crowd flares smoke,
  city street celebration, old film football, vintage stadium, scoreboard, rain on pitch, empty stadium seats.
  Never names of real people, clubs or brands.
- caption: optional on-screen text (Spanish, max 4 words, UPPERCASE) only for key beats such as place/date or the
  score, e.g. "MARACANÁ, 1950" or "MINUTO 93"; otherwise "". At most 4 captions in the whole video.
"""
    return llm.structured(system, prompt, llm.SCHEMA_SCENES, "scene_plan", video_id, max_tokens=12000)


def make_metadata(script_text: str, dossier: dict, tagline: str, video_id: int) -> dict:
    system = "Eres responsable de SEO de YouTube para un canal documental de historia del fútbol en español de España.\n" + EDITORIAL_RULES
    prompt = f"""Genera los metadatos de un YouTube Short sobre «{dossier['case_name']}» ({dossier['country']}, {dossier['period']}).
Guion: {script_text}

- title: máximo 70 caracteres, emocionante pero FIEL al contenido (nada de clickbait engañoso, ni «imágenes reales»,
  ni afirmar cosas que el vídeo no cuenta). Como mucho un emoji.
- description: 2-3 frases de resumen + línea en blanco + «Fuentes:» seguido de la lista de fuentes (título – URL)
  + al final los hashtags. Firma del canal: {tagline}
- hashtags: 3-5, incluyendo #Shorts, #Fútbol y #HistoriaDelFútbol.
- tags: 8-15 etiquetas útiles en español (protagonistas, competición, año, país).
- thumbnail_text: 2-4 palabras en mayúsculas para la portada.
- title_is_accurate: tu evaluación honesta de si el título es fiel al guion.
Fuentes disponibles: {json.dumps(dossier['sources'], ensure_ascii=False)}"""
    return llm.structured(system, prompt, llm.SCHEMA_META, "metadata", video_id, max_tokens=4000)
