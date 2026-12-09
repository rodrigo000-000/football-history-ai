"""Narración con varios motores y respaldo automático.

- edge:       voces neuronales de Microsoft Edge (es-ES-AlvaroNeural). Gratis, sin clave.
              Es un uso no oficial del servicio de lectura de Edge: puede dejar de funcionar.
- piper:      síntesis local en el propio servidor (es_ES-davefx-medium). 100 % gratis y estable.
- elevenlabs: máxima calidad. Plan gratuito: 10.000 créditos/mes, uso NO comercial y obliga a
              citar «elevenlabs.io» en el título. Planes de pago: sin esas restricciones.
Cada motor devuelve el audio y los tiempos de cada palabra (para los subtítulos).
"""
from __future__ import annotations

import asyncio
import re
import subprocess
import sys
from pathlib import Path

from app import settings_store
from app.config import env
from app.logs import log
from app.pipeline import ffmpeg
from app.pipeline.subtitles import Word, words_from_alignment


class TTSResult:
    def __init__(self, path: Path, words: list[Word], engine: str, attribution: str = ""):
        self.path, self.words, self.engine, self.attribution = path, words, engine, attribution


def _edge(text: str, out: Path) -> TTSResult:
    import edge_tts

    cfg = settings_store.get_all()
    comm = edge_tts.Communicate(text, cfg["edge_voice"], rate=cfg["edge_rate"], pitch=cfg["edge_pitch"],
                                boundary="WordBoundary")
    words: list[Word] = []

    async def run():
        with open(out, "wb") as f:
            async for ch in comm.stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "WordBoundary":
                    st = ch["offset"] / 1e7
                    words.append(Word(ch["text"], st, st + ch["duration"] / 1e7))

    asyncio.run(run())
    if not words or out.stat().st_size < 10000:
        raise RuntimeError("Edge TTS no devolvió audio")
    return TTSResult(out, _reattach_punctuation(text, words), "edge")


def _reattach_punctuation(text: str, words: list[Word]) -> list[Word]:
    """Edge devuelve palabras sin puntuación; se recupera del texto original para los subtítulos."""
    tokens = text.split()
    out, ti = [], 0
    for w in words:
        core = re.sub(r"\W", "", w.text.lower())
        while ti < len(tokens) and re.sub(r"\W", "", tokens[ti].lower()) != core and core:
            ti += 1
        if ti < len(tokens):
            out.append(Word(tokens[ti], w.start, w.end))
            ti += 1
        else:
            out.append(w)
    return out


def piper_model() -> Path:
    vdir = env().data_dir / "piper"
    vdir.mkdir(parents=True, exist_ok=True)
    name = settings_store.get("piper_voice")
    model = vdir / f"{name}.onnx"
    baked = Path("/opt/piper") / f"{name}.onnx"  # descargada al construir la imagen Docker
    if not model.exists() and baked.exists():
        return baked
    if not model.exists():
        subprocess.run([sys.executable, "-m", "piper.download_voices", "--download-dir", str(vdir), name],
                       check=True, timeout=600)
    return model


def _piper(text: str, out: Path) -> TTSResult:
    """Piper no da tiempos por palabra: se sintetiza frase a frase (duración exacta de cada
    frase) y dentro de cada frase se reparten los tiempos según la longitud de las palabras."""
    model = piper_model()
    sentences = [s for s in re.split(r"(?<=[.!?…])\s+", text.strip()) if s]
    tmp = out.parent / "piper_parts"
    tmp.mkdir(exist_ok=True)
    parts, words, t = [], [], 0.0
    gap = 0.28
    for i, sent in enumerate(sentences):
        wav = tmp / f"s{i:02d}.wav"
        subprocess.run([sys.executable, "-m", "piper", "-m", str(model), "-f", str(wav),
                        "--length-scale", str(settings_store.get("piper_length_scale"))],
                       input=sent, text=True, check=True, timeout=300, capture_output=True)
        d = ffmpeg.duration(wav)
        toks = sent.split()
        weights = [max(len(re.sub(r"\W", "", w)), 1) + 1 for w in toks]
        lead, speak = 0.08, max(d - 0.16, 0.1)
        acc = t + lead
        for w, wt in zip(toks, weights):
            dur = speak * wt / sum(weights)
            words.append(Word(w, acc, acc + dur))
            acc += dur
        parts.append(wav)
        t += d + gap
    lst = tmp / "list.txt"
    sil = tmp / "gap.wav"
    ffmpeg.run(["-f", "lavfi", "-i", f"anullsrc=r=22050:cl=mono", "-t", str(gap), str(sil)])
    lst.write_text("".join(f"file '{p.as_posix()}'\nfile '{sil.as_posix()}'\n" for p in parts))
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", str(lst), "-ar", "44100", "-b:a", "192k", str(out)])
    return TTSResult(out, words, "piper")


def _elevenlabs(text: str, out: Path, video_id: int) -> TTSResult:
    from app.providers import elevenlabs

    cfg = settings_store.get_all()
    if cfg["elevenlabs_plan"] == "free":
        sub = elevenlabs.subscription()
        left = (sub.get("character_limit") or 0) - (sub.get("character_count") or 0)
        if left < len(text) + 50:
            raise RuntimeError(f"Créditos gratuitos de ElevenLabs agotados ({left} restantes)")
    al = elevenlabs.tts_with_timestamps(text, out, video_id)
    attribution = "elevenlabs.io" if cfg["elevenlabs_plan"] == "free" else ""
    return TTSResult(out, words_from_alignment(al), "elevenlabs", attribution)


def synthesize(text: str, out_dir: Path, video_id: int) -> TTSResult:
    engines = settings_store.get("tts_engines") or ["edge", "piper"]
    errors = []
    for eng in engines:
        try:
            if eng == "edge":
                return _edge(text, out_dir / "narration.mp3")
            if eng == "piper":
                return _piper(text, out_dir / "narration.mp3")
            if eng == "elevenlabs":
                return _elevenlabs(text, out_dir / "narration.mp3", video_id)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{eng}: {exc}")
            log(f"Motor de voz {eng} falló, probando el siguiente: {exc}", "warn", video_id, "voice")
    raise RuntimeError("Ningún motor de voz funcionó: " + " | ".join(errors))
