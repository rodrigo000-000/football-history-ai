"""Vídeo de archivo GRATUITO con movimiento real: Pixabay, Pexels (opcional) y Wikimedia Commons (licencias libres, uso
comercial permitido, sin pago). Se guarda autor y enlace de cada clip para los créditos y
para no repetir clips en vídeos recientes.

Límites: Pexels 200 peticiones/hora y 20.000/mes por defecto; Pixabay 100 peticiones/minuto.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from app.config import env
from app.db import session_scope
from app.models import StockAsset


def _recently_used(days: int = 45) -> set[str]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    with session_scope() as s:
        return {f"{a.source}:{a.source_id}" for a in s.query(StockAsset).filter(StockAsset.used_at >= since).all()}


def _pexels(query: str, min_dur: float) -> list[dict]:
    key = env().pexels_api_key
    if not key:
        return []
    out = []
    for orientation in ("portrait", "landscape"):
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": key},
                         params={"query": query, "orientation": orientation, "per_page": 20, "size": "medium"}, timeout=30)
        if r.status_code != 200:
            continue
        for v in r.json().get("videos", []):
            if v.get("duration", 0) < min_dur:
                continue
            files = [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("height")]
            if not files:
                continue
            # el archivo de mayor resolución sin pasar de 4K
            files.sort(key=lambda f: (f["height"] <= 2160, f["height"] * f["width"]), reverse=True)
            f = files[0]
            out.append(dict(source="pexels", source_id=str(v["id"]), link=f["link"], width=f["width"], height=f["height"],
                            duration=v["duration"], page_url=v.get("url", ""), author=v.get("user", {}).get("name", ""),
                            author_url=v.get("user", {}).get("url", ""), license="Pexels License", portrait=f["height"] > f["width"]))
        if len(out) >= 6:
            break
    return out


def _pixabay(query: str, min_dur: float) -> list[dict]:
    key = env().pixabay_api_key
    if not key:
        return []
    r = requests.get("https://pixabay.com/api/videos/", params={"key": key, "q": query[:100], "per_page": 20,
                                                                  "safesearch": "true"}, timeout=30)
    if r.status_code != 200:
        return []
    out = []
    for h in r.json().get("hits", []):
        if h.get("duration", 0) < min_dur:
            continue
        vids = h.get("videos", {})
        best = next((vids[k] for k in ("large", "medium", "small") if vids.get(k, {}).get("url")), None)
        if not best:
            continue
        out.append(dict(source="pixabay", source_id=str(h["id"]), link=best["url"], width=best.get("width", 0),
                        height=best.get("height", 0), duration=h["duration"], page_url=h.get("pageURL", ""),
                        author=h.get("user", ""), author_url=f"https://pixabay.com/users/{h.get('user','')}-{h.get('user_id','')}/",
                        license="Pixabay Content License", portrait=best.get("height", 0) > best.get("width", 0)))
    return out


WIKI_API = "https://commons.wikimedia.org/w/api.php"
WIKI_UA = {"User-Agent": "ExpedientesOlvidados/1.1 (https://rodrigo000-000.github.io/; videos historicos, 1 peticion/s) python-requests"}
# Solo licencias que permiten uso comercial y obras derivadas sin «compartir igual»
WIKI_OK_LICENSES = ("public domain", "pd", "cc0", "cc by 1", "cc by 2", "cc by 3", "cc by 4", "cc-by-1", "cc-by-2",
                    "cc-by-3", "cc-by-4")


def _wiki_license_ok(lic: str) -> bool:
    l = (lic or "").lower()
    if any(bad in l for bad in ("sa", "nc", "nd")) and "public domain" not in l:
        return False
    return l.startswith(WIKI_OK_LICENSES) or "public domain" in l


def _wikimedia(query: str, min_dur: float) -> list[dict]:
    """Wikimedia Commons: metraje de archivo real (noticiarios, cine antiguo) en dominio público o CC BY.
    Sin clave. Ideal para casos antiguos con etalonaje en blanco y negro."""
    try:
        r = requests.get(WIKI_API, headers=WIKI_UA, timeout=30, params={
            "action": "query", "format": "json", "formatversion": 2, "generator": "search",
            "gsrnamespace": 6, "gsrsearch": f"filetype:video {query}", "gsrlimit": 15,
            "prop": "imageinfo", "iiprop": "url|size|mediatype|extmetadata",
            "iiextmetadatafilter": "LicenseShortName|Artist",
        })
        pages = r.json().get("query", {}).get("pages", []) if r.status_code == 200 else []
    except (requests.RequestException, ValueError):
        return []
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        if ii.get("mediatype") != "VIDEO" or not _wiki_license_ok(lic):
            continue
        if ii.get("size", 0) > 250 * 1024 * 1024 or (ii.get("duration") and ii["duration"] < min_dur):
            continue
        import re as _re

        author = _re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip()[:120] or "Wikimedia Commons"
        out.append(dict(source="wikimedia", source_id=str(p.get("pageid")), link=ii["url"], width=ii.get("width", 0),
                        height=ii.get("height", 0), duration=ii.get("duration", 0),
                        page_url=ii.get("descriptionurl", ""), author=author, author_url=ii.get("descriptionurl", ""),
                        license=lic, portrait=ii.get("height", 0) > ii.get("width", 0)))
    return out


def find_and_download(queries: list[str], min_dur: float, out: Path, video_id: int, exclude: set[str],
                      prefer_archival: bool = False) -> dict:
    """Prueba las consultas en orden (de la más concreta a la más genérica). Fuentes gratuitas:
    Pixabay, Pexels (si tienes clave) y Wikimedia Commons (sin clave)."""
    from app.pipeline import ffmpeg

    used = _recently_used() | exclude
    for q in queries:
        cands = _pixabay(q, min_dur) + _pexels(q, min_dur) + _wikimedia(q, min_dur)
        cands = [c for c in cands if f"{c['source']}:{c['source_id']}" not in used]
        if not cands:
            continue

        def score(c):
            archival = c["source"] == "wikimedia"
            return (archival if prefer_archival else not archival, c["portrait"], min(c["height"], c["width"]) >= 720,
                    min(c["height"], c["width"]))

        cands.sort(key=score, reverse=True)
        c = None
        for cand in cands[:4]:
            hdrs = WIKI_UA if cand["source"] == "wikimedia" else {}
            try:
                with requests.get(cand["link"], stream=True, timeout=300, headers=hdrs) as r:
                    r.raise_for_status()
                    with open(out, "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                if cand["source"] == "wikimedia" and ffmpeg.duration(out) < min_dur:
                    continue
                c = cand
                break
            except Exception:  # noqa: BLE001  (descarga o archivo defectuoso: siguiente candidato)
                continue
        if c is None:
            continue
        with session_scope() as s:
            s.add(StockAsset(source=c["source"], source_id=c["source_id"], page_url=c["page_url"], author=c["author"],
                             author_url=c["author_url"], license=c["license"], query=q, video_id=video_id))
        return {**c, "query": q}
    raise RuntimeError(f"Sin clips de archivo para: {queries}")


def credits(video_id: int) -> list[str]:
    with session_scope() as s:
        rows = s.query(StockAsset).filter_by(video_id=video_id).all()
        out = set()
        for a in rows:
            if a.source == "wikimedia":
                out.add(f"{a.author} ({a.license}, Wikimedia Commons: {a.page_url})")
            elif a.author:
                out.add(f"{a.author} ({a.source.capitalize()})")
        return sorted(out)


def ping() -> str:
    res = []
    if env().pexels_api_key:
        r = requests.get("https://api.pexels.com/videos/search", headers={"Authorization": env().pexels_api_key},
                         params={"query": "rain", "per_page": 1}, timeout=20)
        res.append(f"Pexels {r.status_code}")
    if env().pixabay_api_key:
        r = requests.get("https://pixabay.com/api/videos/", params={"key": env().pixabay_api_key, "q": "rain", "per_page": 3}, timeout=20)
        res.append(f"Pixabay {r.status_code}")
    try:
        res.append(f"Wikimedia Commons: {len(_wikimedia('rain street', 1))} clips libres para 'rain street'")
    except Exception as exc:  # noqa: BLE001
        res.append(f"Wikimedia error {exc}")
    return " · ".join(res)
