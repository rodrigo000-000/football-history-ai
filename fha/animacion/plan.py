"""Animación sincronizada con la voz (sustituye a los clips de archivo cuando `fha_visual` = "animacion").

1. La narración ya tiene el segundo exacto de cada palabra. Se trocea en frases de ~3 s cortando en las
   pausas de la voz, así cada escena empieza justo cuando se empieza a decir su frase.
2. Gemini elige para cada frase una escena del catálogo (marcador, versus, cifra…) y la rellena.
3. Todo número que aparezca en pantalla tiene que estar en el guion verificado o en los hechos del
   dossier; si no, la escena se cambia por un titular sin cifras. Así la animación no añade datos falsos.
4. Cada escena se dibuja a 30 fps con Chromium y se monta con el motor (voz, música, efectos, subtítulos).

Todo se aplica solo dentro del proceso del canal 2; app/ no se modifica.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path

from fha.animacion import plantillas

DURACION_OBJETIVO = 3.2
DURACION_MIN = 1.8
DURACION_MAX = 5.0
ADELANTO = 0.12  # la imagen entra un instante antes de que suene la frase

ETIQUETA = "Animación ilustrativa"
AVISO_DESCRIPCION = ("⚠️ Animación ilustrativa hecha por ordenador: no son imágenes reales de los hechos. "
                     "Narración con voz sintética.")


# --------------------------------------------------------------------------- 1. frases

def trocear(palabras: list[tuple[str, float, float]]) -> list[tuple[int, int]]:
    """Divide la narración en tramos [i, j) de ~3 s, cortando preferentemente en las pausas.

    Programación dinámica: coste = (duración − objetivo)² − 8 × pausa al final del tramo.
    """
    n = len(palabras)
    if n == 0:
        return []

    def pausa(j: int) -> float:  # silencio tras la palabra j-1
        if j >= n:
            return 0.6
        return max(0.0, palabras[j][1] - palabras[j - 1][2])

    INF = float("inf")
    mejor = [INF] * (n + 1)
    corte = [0] * (n + 1)
    mejor[0] = 0.0
    for j in range(1, n + 1):
        for i in range(j - 1, -1, -1):
            dur = palabras[j - 1][2] - palabras[i][1]
            if dur > DURACION_MAX and j - i > 1:
                break
            ultimo = j == n
            if dur < DURACION_MIN and not (ultimo or i == 0 and j == n):
                continue
            c = mejor[i] + (dur - DURACION_OBJETIVO) ** 2 - 8 * min(pausa(j), 0.6)
            if c < mejor[j]:
                mejor[j], corte[j] = c, i
    if mejor[n] == INF:  # narración rarísima: tramos de tamaño fijo
        paso = max(1, n // max(1, round((palabras[-1][2] - palabras[0][1]) / DURACION_OBJETIVO)))
        return [(i, min(i + paso, n)) for i in range(0, n, paso)]
    tramos = []
    j = n
    while j > 0:
        tramos.append((corte[j], j))
        j = corte[j]
    return tramos[::-1]


def secciones_por_palabra(script: dict, n_palabras: int) -> list[str]:
    """Sección del guion (hook, context…) de cada palabra de la voz, por proporción de palabras."""
    claves = ["hook", "context", "story", "investigation", "ending"]
    cuentas = [len((script.get(k) or "").split()) for k in claves]
    total = max(sum(cuentas), 1)
    out = []
    for w in range(n_palabras):
        pos = (w + 0.5) / n_palabras * total
        acum = 0
        for k, c in zip(claves, cuentas):
            acum += c
            if pos <= acum:
                out.append(k)
                break
        else:
            out.append("ending")
    return out


# --------------------------------------------------------------------------- 2. elección de escenas

ESQUEMA = {
    "type": "object",
    "properties": {
        "escenas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "plantilla": {"type": "string", "enum": list(plantillas.PLANTILLAS)},
                    "titulo": {"type": "string"},
                    "subtitulo": {"type": "string"},
                    "icono": {"type": "string", "enum": plantillas.ICONOS},
                    "equipo_a": {"type": "string"},
                    "siglas_a": {"type": "string"},
                    "colores_a": {"type": "array", "items": {"type": "string"}},
                    "equipo_b": {"type": "string"},
                    "siglas_b": {"type": "string"},
                    "colores_b": {"type": "array", "items": {"type": "string"}},
                    "goles_a": {"type": "string"},
                    "goles_b": {"type": "string"},
                    "minuto": {"type": "string"},
                    "cifra": {"type": "string"},
                    "unidad": {"type": "string"},
                    "fecha": {"type": "string"},
                    "lugar": {"type": "string"},
                    "dorsal": {"type": "string"},
                    "bocadillo": {"type": "string"},
                    "items": {"type": "array", "items": {"type": "string"}},
                    "sfx": {"type": "string", "enum": plantillas.SFX},
                },
                "required": ["n", "plantilla", "titulo", "subtitulo", "icono", "equipo_a", "siglas_a", "colores_a",
                             "equipo_b", "siglas_b", "colores_b", "goles_a", "goles_b", "minuto", "cifra", "unidad",
                             "fecha", "lugar", "dorsal", "bocadillo", "items", "sfx"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["escenas"],
    "additionalProperties": False,
}


def pedir_escenas(frases: list[str], script: dict, dossier: dict, video_id: int) -> list[dict]:
    from app.providers import llm

    hechos = "\n".join(f"- {f['claim']}" for f in dossier.get("facts", []) if not f.get("disputed"))
    lista = "\n".join(f"{i + 1}. «{t}»" for i, t in enumerate(frases))
    system = ("Eres director de arte de un canal de Shorts de historia del fútbol hecho con animación plana "
              "(motion graphics), como un dibujo animado deportivo. Cada frase de la voz tiene su propia escena "
              "y lo que se ve debe ilustrar exactamente lo que se está diciendo en ese momento.")
    prompt = f"""Historia: «{dossier.get('case_name', '')}» ({dossier.get('country', '')}, {dossier.get('period', '')}).

FRASES DE LA NARRACIÓN, en orden (una escena por frase, exactamente {len(frases)} escenas, n = número de frase):
{lista}

HECHOS VERIFICADOS (única fuente de datos que puedes poner en pantalla):
{hechos}

CATÁLOGO DE ESCENAS:
{plantillas.describir_para_ia()}

Reglas:
- Elige la escena que mejor muestre lo que dice ESA frase: si nombra un resultado → marcador; dos equipos → versus;
  una cifra → cifra; una fecha o un estadio → fecha_lugar; una táctica o jugada → pizarra; un jugador → jugador;
  un título ganado → trofeo; un minuto → cronometro; la afición o el ambiente → estadio; si no, titular.
- Variedad: no repitas la misma escena en frases seguidas salvo que sea imprescindible. La primera escena (gancho)
  debe impactar.
- Todos los textos en español de España y en MAYÚSCULAS cortas: titulo 1-4 palabras, subtitulo máx. 5 palabras.
- PROHIBIDO inventar: cualquier número, fecha, resultado, minuto o dorsal que pongas tiene que aparecer en la frase
  o en los hechos verificados. Si no lo sabes, deja el campo vacío "" y usa otra escena.
- colores_a / colores_b: 2 colores hexadecimales (#RRGGBB) de la equipación real de cada equipo si son conocidos;
  si no, ["#2ECC71", "#FFFFFF"] y ["#D4AF37", "#111111"].
- siglas: 2-4 letras (p. ej. ESP, BRA, RMA). Nunca escudos ni logotipos reales, solo siglas.
- jugador: el titulo es el nombre tal cual aparece en la narración. bocadillo solo si es una exclamación genérica
  ("¡GOL!", "¡VAMOS!"), nunca una cita atribuida a alguien.
- items (solo lista): 2-3 textos de máx. 28 caracteres.
- sfx: "impact" en el gancho, "whistle" al empezar o acabar un partido, "crowd_roar" en un gol o una celebración,
  "whoosh" en algún cambio de tema; en el resto "". Como mucho un efecto cada 3 escenas.
- Los campos que no use la escena van vacíos ("" o [])."""
    datos = llm.structured(system, prompt, ESQUEMA, "animacion", video_id, max_tokens=12000)
    por_n = {e.get("n"): e for e in datos.get("escenas", [])}
    lista_e = datos.get("escenas", [])
    out = []
    for i in range(len(frases)):
        e = por_n.get(i + 1) or (lista_e[i] if i < len(lista_e) else {})
        out.append(dict(e))
    return out


# --------------------------------------------------------------------------- 3. validación

def _sin_tildes(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")


def numeros(texto: str) -> list[str]:
    """Números de un texto, normalizados: «100.000» → «100000», «90+3» → «90», «3»."""
    out = []
    for m in re.findall(r"\d[\d.,]*", texto or ""):
        m = m.rstrip(".,")
        out.append(re.sub(r"[.,](?=\d{3}\b)", "", m))
    return out


def corpus_verificado(script: dict, dossier: dict) -> set[str]:
    partes = [script.get("full_text", "")] + [script.get(k, "") for k in ("hook", "context", "story", "investigation", "ending")]
    partes += [f.get("claim", "") for f in dossier.get("facts", []) if not f.get("disputed")]
    partes += [dossier.get("period", ""), dossier.get("case_name", "")]
    nums = set()
    for p in partes:
        nums.update(numeros(p))
    return nums


CAMPOS_TEXTO = ("titulo", "subtitulo", "equipo_a", "equipo_b", "goles_a", "goles_b", "minuto", "cifra", "unidad",
                "fecha", "lugar", "dorsal", "bocadillo")

REQUISITOS = {
    "titular": ("titulo",), "versus": ("equipo_a", "equipo_b"), "marcador": ("goles_a", "goles_b"),
    "cifra": ("cifra",), "fecha_lugar": ("fecha",), "pizarra": ("titulo",), "jugador": ("titulo",),
    "lista": ("items",), "trofeo": ("titulo",), "cronometro": ("minuto",), "estadio": ("titulo",),
}


def validar(spec: dict, verificados: set[str], frase: str) -> tuple[dict, list[str]]:
    """Devuelve la escena lista para dibujar y la lista de problemas encontrados (si los hubo, se simplifica)."""
    problemas = []
    s = {k: (str(spec.get(k) or "").strip()[:60]) for k in CAMPOS_TEXTO}
    s["plantilla"] = spec.get("plantilla") if spec.get("plantilla") in plantillas.PLANTILLAS else "titular"
    s["icono"] = spec.get("icono") if spec.get("icono") in plantillas.ICONOS else "balon"
    s["sfx"] = spec.get("sfx") if spec.get("sfx") in plantillas.SFX else ""
    s["colores_a"] = [c for c in (spec.get("colores_a") or []) if isinstance(c, str)][:2]
    s["colores_b"] = [c for c in (spec.get("colores_b") or []) if isinstance(c, str)][:2]
    s["items"] = [str(i).strip()[:34] for i in (spec.get("items") or []) if str(i).strip()][:3]
    s["siglas_a"] = plantillas.siglas(s["equipo_a"], str(spec.get("siglas_a") or ""))
    s["siglas_b"] = plantillas.siglas(s["equipo_b"], str(spec.get("siglas_b") or ""))
    if s["plantilla"] == "jugador" and s["bocadillo"] and len(s["bocadillo"].split()) > 3:
        s["bocadillo"] = ""

    # números no verificados: fuera
    numeros_frase = set(numeros(frase))
    for k in CAMPOS_TEXTO + ("items",):
        valores = s[k] if k == "items" else [s[k]]
        for v in valores:
            for num in numeros(v):
                if num not in verificados and num not in numeros_frase:
                    problemas.append(f"{k}: «{v}» contiene {num}, que no está en los hechos verificados")
    if problemas:
        malos = {p.split(":")[0] for p in problemas}
        for k in malos:
            if k == "items":
                s["items"] = [i for i in s["items"] if all(n in verificados or n in numeros_frase for n in numeros(i))]
            else:
                s[k] = ""
    faltan = [k for k in REQUISITOS[s["plantilla"]] if not s.get(k)]
    if s["plantilla"] == "lista" and len(s["items"]) < 2:
        faltan.append("items")
    if faltan:
        problemas.append(f"{s['plantilla']} sin {', '.join(faltan)}: se usa un titular")
        s["plantilla"] = "titular"
        if not s["titulo"] or numeros(s["titulo"]) and any(n not in verificados for n in numeros(s["titulo"])):
            s["titulo"] = titulo_de_frase(frase)
    return s, problemas


VACIAS = {"de", "la", "el", "los", "las", "y", "a", "en", "un", "una", "que", "con", "por", "del", "al", "su", "se",
          "lo", "es", "fue", "era", "para", "como", "pero", "mas", "más", "sus", "le", "les", "ya", "no", "o"}


def titulo_de_frase(frase: str) -> str:
    """Titular de emergencia: las 3 palabras con más peso de la frase (sin números)."""
    palabras = [re.sub(r"[^\wÁÉÍÓÚÑÜáéíóúñü]", "", p) for p in frase.split()]
    utiles = [p for p in palabras if p and not p.isdigit() and _sin_tildes(p) not in VACIAS]
    return " ".join(utiles[:3]).upper() or "FOOTBALL HISTORY"


# --------------------------------------------------------------------------- 4. pasos del motor

def activo() -> bool:
    from app import settings_store

    return settings_store.get("fha_visual") == "animacion"


def paso_planificar(video_id: int) -> None:
    from app.db import session_scope
    from app.logs import log
    from app.models import Scene, Video
    from app.pipeline import orchestrator as orq

    v = orq._get(video_id)
    palabras = [tuple(w) for w in v.voice["words"]]
    total = v.voice["duration"] + orq.NARRATION_DELAY + orq.TAIL
    tramos = trocear(palabras)
    frases = [" ".join(p[0] for p in palabras[i:j]) for i, j in tramos]
    secciones = secciones_por_palabra(v.script, len(palabras))
    dossier = orq._dossier(video_id)
    pedidas = pedir_escenas(frases, v.script, dossier, video_id)
    verificados = corpus_verificado(v.script, dossier)

    inicios = [0.0] + [max(0.0, palabras[i][1] + orq.NARRATION_DELAY - ADELANTO) for i, _ in tramos[1:]]
    duraciones = [(inicios[k + 1] if k + 1 < len(inicios) else total) - inicios[k] for k in range(len(inicios))]
    efectos = 0
    avisos: list[str] = []
    with session_scope() as s:
        s.query(Scene).filter_by(video_id=video_id).delete()
        for k, ((i, j), frase, pedida) in enumerate(zip(tramos, frases, pedidas)):
            spec, problemas = validar(pedida, verificados, frase)
            spec["_n"] = k
            avisos += [f"Escena {k}: {p}" for p in problemas]
            sfx = spec.pop("sfx", "")
            if k == 0 and not sfx:
                sfx = "impact"
            if sfx and k - efectos < 3 and k != 0:
                sfx = ""
            if sfx:
                efectos = k
            s.add(Scene(video_id=video_id, idx=k, section=secciones[i], start_s=inicios[k], duration_s=duraciones[k],
                        image_prompt=json.dumps(spec, ensure_ascii=False), motion_prompt="animacion",
                        sfx=sfx, caption="", stock_queries=[]))
        vv = s.get(Video, video_id)
        vv.scene_plan = {"character_bible": "", "total": total, "modo": "animacion",
                         "frases": frases}
        vv.status = "scenes_planned"
    # el registro abre su propia conexión: escribirlo con la sesión anterior abierta bloquea SQLite
    for a in avisos:
        log(a, "warn", video_id, "scenes")
    log(f"Animación: {len(tramos)} escenas sincronizadas con la voz", video_id=video_id, step="scenes")


def dir_fuentes() -> Path:
    from app.config import env

    return env().assets_dir / "fonts"


def paso_animar(video_id: int) -> None:
    from app.db import session_scope
    from app.logs import log
    from app.models import Scene
    from app.pipeline import assemble
    from app.pipeline import orchestrator as orq
    from fha.animacion.render import Renderizador

    escenas = orq._scenes(video_id)
    with Renderizador(dir_fuentes()) as r:
        for sc in escenas:
            clip = orq.vdir(video_id) / f"anim_{sc.idx:02d}.mp4"
            clave = orq.vdir(video_id) / f"key_{sc.idx:02d}.jpg"
            if sc.clip_path and Path(sc.clip_path).exists():
                continue
            spec = json.loads(sc.image_prompt or "{}")
            r.clip(spec, sc.duration_s + assemble.XFADE, clip, clave)
            with session_scope() as s:
                row = s.get(Scene, sc.id)
                row.clip_path, row.keyframe_path, row.provider = str(clip), str(clave), "animacion"
    orq._set(video_id, status="clips_done")
    log(f"Animación dibujada: {len(escenas)} escenas", video_id=video_id, step="clips")


# --------------------------------------------------------------------------- 5. instalación

_instalado = False


def instalar() -> None:
    """Engancha la animación al motor. Si `fha_visual` no es "animacion", todo sigue como antes."""
    global _instalado
    if _instalado:
        return
    from app.pipeline import assemble, orchestrator as orq, subtitles

    for mod, attr in ((orq, "STEPS"), (orq, "step_stock"), (orq, "step_plan_scenes"), (orq, "step_metadata"),
                      (orq, "NARRATION_DELAY"), (orq, "TAIL"), (assemble, "normalize_clip"), (assemble, "XFADE"),
                      (subtitles, "build_ass")):
        if not hasattr(mod, attr):
            raise RuntimeError(f"El motor ya no tiene {mod.__name__}.{attr}: revisa fha/animacion/plan.py")

    plan_original, stock_original, meta_original = orq.step_plan_scenes, orq.step_stock, orq.step_metadata
    normalizar_original, subs_original = assemble.normalize_clip, subtitles.build_ass

    def planificar(video_id: int) -> None:
        return paso_planificar(video_id) if activo() else plan_original(video_id)

    def clips(video_id: int) -> None:
        return paso_animar(video_id) if activo() else stock_original(video_id)

    def metadatos(video_id: int) -> None:
        meta_original(video_id)
        if not activo():
            return
        from app.db import session_scope
        from app.models import Video

        viejo = "⚠️ Imágenes de archivo ilustrativas: no corresponden a los hechos reales. Narración con voz sintética."
        with session_scope() as s:
            v = s.get(Video, video_id)
            m = dict(v.metadata_ or {})
            m["description"] = (m.get("description") or "").replace(viejo, AVISO_DESCRIPCION)
            if AVISO_DESCRIPCION not in m["description"]:
                m["description"] = AVISO_DESCRIPCION + "\n\n" + m["description"]
            v.metadata_ = m

    def normalizar(src, dst, needed, grade="none"):
        if Path(src).name.startswith("anim_"):
            return Path(src)  # ya está a 1080x1920, 30 fps y con la duración exacta
        return normalizar_original(src, dst, needed, grade)

    def subtitulos(*args, **kwargs):
        if activo() and kwargs.get("label") == "Imágenes ilustrativas":
            kwargs["label"] = ETIQUETA
        return subs_original(*args, **kwargs)

    orq.step_plan_scenes, orq.step_stock, orq.step_metadata = planificar, clips, metadatos
    orq.STEPS[:] = [(n, {plan_original: planificar, meta_original: metadatos}.get(f, f)) for n, f in orq.STEPS]
    assemble.normalize_clip = normalizar
    subtitles.build_ass = subtitulos
    _instalado = True
