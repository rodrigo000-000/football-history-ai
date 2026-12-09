"""Control de calidad automático del vídeo final y del texto. Si algo falla, no se publica."""
from __future__ import annotations

import re
from pathlib import Path

from app.pipeline import ffmpeg

GRAPHIC_TERMS = [
    "sangre", "sangriento", "descuartiz", "degoll", "mutil", "decapit", "vísceras", "visceras",
    "apuñal", "acuchill", "estrangul", "cadáver mutilado", "gore", "desmembr", "tortur",
]
MISLEADING_TITLE = [
    "imágenes reales", "imagenes reales", "vídeo real", "video real", "grabación real", "100% real",
    "nunca visto", "filtrado",
]


def text_checks(script_text: str, title: str, min_words: int, max_words: int) -> list[str]:
    problems = []
    n = len(script_text.split())
    if not (min_words - 5 <= n <= max_words + 10):
        problems.append(f"Guion con {n} palabras (objetivo {min_words}-{max_words})")
    low = script_text.lower()
    for t in GRAPHIC_TERMS:
        if t in low:
            problems.append(f"Término gráfico en el guion: «{t}»")
    tl = title.lower()
    for t in MISLEADING_TITLE:
        if t in tl:
            problems.append(f"Título potencialmente engañoso: «{t}»")
    if len(title) > 100 or len(title) < 15:
        problems.append("Longitud de título fuera de rango")
    if re.match(r"^(hola|hoy vamos|bienvenid)", low.strip()):
        problems.append("El guion empieza con una introducción prohibida")
    return problems


def video_checks(path: Path, ass_events: int, words: int, min_s: float = 40, max_s: float = 70) -> dict:
    report: dict = {"errors": [], "warnings": []}
    info = ffmpeg.probe(path)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    dur = float(info["format"]["duration"])
    report["duration_s"] = round(dur, 2)
    if not v:
        report["errors"].append("Sin pista de vídeo")
    else:
        report["resolution"] = f"{v['width']}x{v['height']}"
        if (v["width"], v["height"]) != (1080, 1920):
            report["errors"].append(f"Resolución incorrecta {v['width']}x{v['height']}")
        if v.get("codec_name") != "h264":
            report["errors"].append("Códec de vídeo no es H.264")
    if not a:
        report["errors"].append("Sin pista de audio")
    if not (min_s <= dur <= max_s):
        report["errors"].append(f"Duración {dur:.1f}s fuera de rango {min_s}-{max_s}s")
    if a:
        vol = ffmpeg.volume_stats(path)
        report["audio"] = vol
        if vol["mean_db"] < -35:
            report["errors"].append(f"Audio demasiado bajo o silencio (media {vol['mean_db']} dB)")
        if vol["max_db"] > -0.1:
            report["warnings"].append("Picos de audio cerca de 0 dBFS")
    black = ffmpeg.black_seconds(path)
    report["black_s"] = round(black, 2)
    if black > 1.5:
        report["errors"].append(f"{black:.1f}s de negro en el vídeo")
    frozen = ffmpeg.frozen_seconds(path)
    report["frozen_s"] = round(frozen, 2)
    if frozen > 6:
        report["errors"].append(f"{frozen:.1f}s de imagen congelada (posible clip defectuoso)")
    elif frozen > 3:
        report["warnings"].append(f"{frozen:.1f}s de imagen congelada")
    if ass_events < max(5, words // 4):
        report["errors"].append(f"Subtítulos insuficientes ({ass_events} eventos para {words} palabras)")
    report["passed"] = not report["errors"]
    return report
