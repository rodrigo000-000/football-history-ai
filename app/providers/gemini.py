"""Google Gemini (nivel gratuito de Google AI Studio) con «Grounding with Google Search».

Nivel gratuito (dic-2026): la búsqueda con Google solo es gratis en Gemini 2.5 Flash/Flash-Lite,
que Google ya no ofrece a cuentas nuevas. Por eso: se prueba una cadena de modelos y, si ninguno
puede buscar gratis, la investigación se hace con Wikipedia (es/en) y el modelo solo puede usar esos textos.
Aviso: en el nivel gratuito Google puede usar los textos enviados para mejorar sus productos.
"""
from __future__ import annotations

import copy
import json
import re
import time
from typing import Any

import requests
from google import genai
from google.genai import errors, types

from app import budget, settings_store
from app.config import env
from app.logs import log

_client: genai.Client | None = None


def client() -> genai.Client:
    global _client
    if _client is None:
        if not env().gemini_api_key:
            raise RuntimeError("Falta GEMINI_API_KEY")
        _client = genai.Client(api_key=env().gemini_api_key)
    return _client


def _retry(fn, attempts: int = 6):
    delay = 20
    for i in range(attempts):
        try:
            return fn()
        except errors.APIError as exc:
            code = getattr(exc, "code", 0)
            msg = str(exc)
            if code == 429 and ("limit: 0" in msg or "per day" in msg.lower() or "PerDay" in msg):
                raise  # sin cuota gratuita o cuota diaria agotada: esperar no sirve

            if code in (429, 500, 503) and i < attempts - 1:
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            raise


def _record(resp: Any, kind: str, video_id: int | None, model: str, searches: int = 0) -> None:
    u = getattr(resp, "usage_metadata", None)
    toks = (getattr(u, "total_token_count", 0) or 0) if u else 0
    budget.record("gemini", kind, 0.0, units=toks, video_id=video_id,
                  detail=f"model={model} tokens={toks} grounded_calls={searches} (nivel gratuito)")


def _resolve(url: str) -> str:
    """Las fuentes de Grounding vienen como enlaces de redirección: obtenemos la URL real."""
    if "vertexaisearch" not in url and "grounding-api-redirect" not in url:
        return url
    try:
        r = requests.head(url, allow_redirects=False, timeout=10)
        return r.headers.get("Location", url)
    except requests.RequestException:
        return url


# Google retira modelos con frecuencia («no longer available to new users»). Probamos en orden
# y recordamos los que no existen para esta clave.
# Nivel gratuito medido (dic-2026): Flash-Lite 15 RPM / 500 al día; Flash 5 RPM / 20 al día (no da para un vídeo).
SEARCH_CHAIN = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite", "gemini-2.5-flash"]
TEXT_CHAIN = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview"]
MIN_INTERVAL = 4.5  # segundos entre peticiones (15 por minuto)
_last_call = 0.0
_dead: set[str] = set()
_no_search: set[str] = set()


def _chain(setting: str, default: list[str]) -> list[str]:
    first = settings_store.get(setting)
    out = list(dict.fromkeys(([first] if first else []) + default))
    return [m for m in out if m not in _dead]


def _suggested(exc: Exception) -> str | None:
    m = re.search(r"use (?:models/)?(gemini-[\w.\-]+)", str(exc))
    return m.group(1) if m else None


def _model_unusable(exc: errors.APIError) -> bool:
    code = getattr(exc, "code", 0)
    msg = str(exc).lower()
    return code == 404 or (code in (400, 403) and ("model" in msg or "not supported" in msg or "not available" in msg))


def _generate(models: list[str], prompt: str, config: types.GenerateContentConfig, search: bool):
    last: Exception | None = None
    tried: list[str] = []
    queue = [m for m in models if not (search and m in _no_search)]
    while queue:
        model = queue.pop(0)
        if model in tried:
            continue
        tried.append(model)

        def call():
            global _last_call
            wait = _last_call + MIN_INTERVAL - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last_call = time.monotonic()
            return client().models.generate_content(model=model, contents=prompt, config=config)
        try:
            return model, _retry(call, attempts=3 if search else 4)
        except errors.APIError as exc:
            last = exc
            code = getattr(exc, "code", 0)
            if _model_unusable(exc):
                if code == 404:
                    _dead.add(model)
                elif search:
                    _no_search.add(model)
                sug = _suggested(exc)
                if sug and sug not in tried:
                    queue.insert(0, sug)
                log(f"Gemini: {model} no disponible ({code}); pruebo el siguiente.", "warn", step="gemini")
                continue
            if code in (500, 502, 503, 504):  # modelo saturado tras reintentos: probamos otro
                log(f"Gemini: {model} saturado ({code}); pruebo el siguiente.", "warn", step="gemini")
                continue
            if code == 429:  # sin cuota (de búsqueda o diaria) en este modelo: siguiente modelo
                if search:
                    _no_search.add(model)
                else:
                    _dead.add(model)
                log(f"Gemini: {model} sin cuota {'de búsqueda ' if search else ''}(429); pruebo el siguiente.",
                    "warn", step="gemini")
                continue
            raise
    raise RuntimeError(f"Ningún modelo de Gemini disponible ({', '.join(tried)}): {last}")


def _text_with_sources(resp) -> str:
    text = resp.text or ""
    sources = []
    try:
        gm = resp.candidates[0].grounding_metadata
        for ch in (gm.grounding_chunks or []):
            if ch.web and ch.web.uri:
                sources.append(f"- {ch.web.title or ch.web.domain or ''}: {_resolve(ch.web.uri)}")
    except (AttributeError, IndexError, TypeError):
        pass
    if sources:
        text += "\n\nFUENTES CONSULTADAS (Google Search):\n" + "\n".join(dict.fromkeys(sources))
    return text, bool(sources)


def run_with_web(system: str, prompt: str, kind: str, video_id: int | None) -> str:
    if not settings_store.get("gemini_google_search"):
        return _run_with_wikipedia(system, prompt, kind, video_id)
    cfg = types.GenerateContentConfig(system_instruction=system,
                                      tools=[types.Tool(google_search=types.GoogleSearch())], temperature=0.3)
    try:
        model, resp = _generate(_chain("gemini_search_model", SEARCH_CHAIN), prompt, cfg, search=True)
        _record(resp, kind, video_id, model, 1)
        text, grounded = _text_with_sources(resp)
        if grounded and text.strip():
            return text
        log(f"Gemini ({model}) respondió sin fuentes web; uso la investigación en Wikipedia.", "warn", video_id, "gemini")
    except RuntimeError as exc:
        log(f"Búsqueda de Google no disponible en el nivel gratuito: {exc}. Uso Wikipedia.", "warn", video_id, "gemini")
    return _run_with_wikipedia(system, prompt, kind, video_id)


# ---------- Alternativa sin Google Search: Wikipedia (gratis, sin clave) ----------
# Política de Wikimedia: User-Agent con nombre, versión y forma de contacto; sin él se bloquea (429/403).
WIKI_UA = (f"ExpedientesOlvidados/1.1 (https://rodrigo000-000.github.io/; investigacion historica, 1 peticion/s) "
           f"python-requests/{requests.__version__}")
_wiki_last = 0.0


def wiki_get(lang: str, params: dict) -> dict:
    global _wiki_last
    for attempt in range(4):
        wait = _wiki_last + 1.0 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _wiki_last = time.monotonic()
        r = requests.get(f"https://{lang}.wikipedia.org/w/api.php", timeout=20,
                         headers={"User-Agent": WIKI_UA, "Api-User-Agent": WIKI_UA},
                         params={**params, "format": "json", "formatversion": 2, "maxlag": 5})
        if r.status_code in (429, 503) and attempt < 3:
            try:
                delay = min(float(r.headers.get("Retry-After", 0)) or 5 * (attempt + 1), 30)
            except ValueError:
                delay = 5 * (attempt + 1)
            time.sleep(delay)
            continue
        r.raise_for_status()
        return r.json()
    return {}


def _plain(system: str, prompt: str, kind: str, video_id: int | None, temperature: float = 0.3) -> str:
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    model, resp = _generate(_chain("gemini_model", TEXT_CHAIN), prompt, cfg, search=False)
    _record(resp, kind, video_id, model)
    return resp.text or ""


def wiki_search(query: str, lang: str, limit: int = 4) -> list[str]:
    data = wiki_get(lang, {"action": "query", "list": "search", "srsearch": query, "srlimit": limit})
    return [x["title"] for x in data.get("query", {}).get("search", [])]


def wiki_extract(title: str, lang: str, max_chars: int = 9000) -> tuple[str, str]:
    data = wiki_get(lang, {"action": "query", "prop": "extracts|info", "explaintext": 1, "inprop": "url",
                           "titles": title, "redirects": 1})
    pages = data.get("query", {}).get("pages", [])
    if not pages or pages[0].get("missing"):
        return "", ""
    pg = pages[0]
    return (pg.get("extract") or "")[:max_chars], pg.get("fullurl") or f"https://{lang}.wikipedia.org/wiki/{title}"


def wiki_langlinks(title: str, lang: str, langs=("es", "en", "fr", "de", "it", "pt")) -> list[tuple[str, str]]:
    data = wiki_get(lang, {"action": "query", "prop": "langlinks", "titles": title, "redirects": 1, "lllimit": 500})
    pages = data.get("query", {}).get("pages", [])
    links = pages[0].get("langlinks", []) if pages else []
    return [(x["lang"], x["title"]) for x in links if x.get("lang") in langs and x.get("lang") != lang]


def _run_with_wikipedia(system: str, prompt: str, kind: str, video_id: int | None) -> str:
    qtxt = _plain("Devuelves solo búsquedas para Wikipedia, una por línea, sin numerar ni comentar.",
                  "Para responder a la tarea de abajo, escribe 6 búsquedas cortas de Wikipedia: 3 en castellano "
                  "(prefijo 'es: ') y 3 en inglés (prefijo 'en: '). Nombres propios de casos, personas, lugares y años.\n\n"
                  f"TAREA:\n{prompt[:4000]}", kind + "_queries", video_id, temperature=0.2)
    titles: list[tuple[str, str]] = []
    queries: list[tuple[str, str]] = []
    for line in qtxt.splitlines():
        line = line.strip().strip("-*• ")
        if ":" not in line[:4]:
            continue
        lang, q = line[:2].lower(), line[3:].strip()
        if lang not in ("es", "en") or not q:
            continue
        queries.append((lang, q))
        try:
            for t in wiki_search(q, lang, 3):
                if (lang, t) not in titles:
                    titles.append((lang, t))
        except requests.RequestException as exc:
            log(f"Wikipedia ({lang}) no responde: {exc}", "warn", video_id, "wikipedia")
    # el artículo principal en otras ediciones de Wikipedia (comunidades de editores y referencias distintas)
    if titles:
        try:
            for lt in wiki_langlinks(titles[0][1], titles[0][0])[:4]:
                if lt not in titles:
                    titles.insert(1, lt)
        except (requests.RequestException, KeyError, IndexError):
            pass
    docs, urls, total = [], [], 0
    for lang, t in titles[:12]:
        try:
            txt, url = wiki_extract(t, lang)
        except requests.RequestException:
            continue
        if len(txt) < 400:
            continue
        docs.append(f"### {t} ({url})\n{txt}")
        urls.append(f"- Wikipedia ({lang}) · {t}: {url}")
        total += len(txt)
        if total > 70000:
            break
    if not docs:
        log("La API de Wikipedia no responde desde aquí; leo las páginas a través de Gemini (URL context).",
            "warn", video_id, "wikipedia")
        return _run_with_url_context(system, prompt, queries, kind, video_id)
    corpus = "\n\n".join(docs)
    text = _plain(system + "\n\nIMPORTANTE: no tienes buscador. Usa EXCLUSIVAMENTE los documentos de Wikipedia "
                  "que se te dan; si un dato no aparece en ellos, no lo afirmes. Para cada dato cita la URL de TODOS los "
                  "documentos que lo respaldan (cada edición de Wikipedia en otro idioma es una fuente distinta).",
                  f"{prompt}\n\nDOCUMENTOS (Wikipedia, descargados ahora):\n\n{corpus}", kind, video_id)
    return text + "\n\nFUENTES CONSULTADAS (Wikipedia):\n" + "\n".join(urls)


def _run_with_url_context(system: str, prompt: str, queries: list[tuple[str, str]], kind: str,
                          video_id: int | None) -> str:
    """Google descarga las páginas de Wikipedia por nosotros (herramienta url_context), así no dependemos
    de que Wikipedia acepte peticiones desde los servidores de GitHub."""
    from urllib.parse import quote

    urls = []
    for lang, q in queries[:6]:
        urls.append(f"https://{lang}.wikipedia.org/wiki/{quote(q.replace(' ', '_'))}")
        urls.append(f"https://{lang}.wikipedia.org/w/index.php?search={quote(q)}&title=Special:Search&go=Go")
    if not urls:
        raise RuntimeError("Sin fuentes: no se pudieron preparar búsquedas en Wikipedia.")
    cfg = types.GenerateContentConfig(
        system_instruction=system + "\n\nIMPORTANTE: usa EXCLUSIVAMENTE el contenido de las páginas de Wikipedia "
        "que puedas abrir de la lista. Si un dato no aparece en ellas, no lo afirmes. Cita la URL real de cada "
        "página para cada dato (cada edición de Wikipedia en otro idioma cuenta como fuente distinta).",
        tools=[types.Tool(url_context=types.UrlContext())], temperature=0.3)
    model, resp = _generate(_chain("gemini_model", TEXT_CHAIN), f"{prompt}\n\nPÁGINAS A LEER:\n" + "\n".join(urls),
                            cfg, search=False)
    _record(resp, kind, video_id, model)
    ok = []
    try:
        for m in resp.candidates[0].url_context_metadata.url_metadata or []:
            if "SUCCESS" in str(m.url_retrieval_status):
                ok.append(m.retrieved_url)
    except (AttributeError, IndexError, TypeError):
        pass
    if not ok:
        raise RuntimeError("Sin fuentes: ni Google Search ni Wikipedia devolvieron información verificable.")
    return (resp.text or "") + "\n\nFUENTES CONSULTADAS (Wikipedia, vía Google):\n" + "\n".join(f"- {u}" for u in ok)


def _clean_schema(s: Any) -> Any:
    if isinstance(s, dict):
        return {k: _clean_schema(v) for k, v in s.items() if k != "additionalProperties"}
    if isinstance(s, list):
        return [_clean_schema(x) for x in s]
    return s


def structured(system: str, prompt: str, schema: dict, kind: str, video_id: int | None) -> dict:
    cfg = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                      response_json_schema=_clean_schema(copy.deepcopy(schema)), temperature=0.4)
    model, resp = _generate(_chain("gemini_model", TEXT_CHAIN), prompt, cfg, search=False)
    _record(resp, kind, video_id, model)
    return json.loads(resp.text)


def ping() -> str:
    m, r = _generate(_chain("gemini_model", TEXT_CHAIN), "Responde solo: OK", types.GenerateContentConfig(), search=False)
    return f"OK · {m} · {(r.text or '').strip()[:20]}"
