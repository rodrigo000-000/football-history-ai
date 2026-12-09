"""Música ambiental generada por código (gratis y sin derechos de terceros).

Capas: dron grave con trémolo lento + quinta + pulso tipo latido + ruido filtrado («aire»).
No sustituye a una banda sonora compuesta, pero da atmósfera de documental oscuro.
Para más calidad, copia pistas gratuitas de la YouTube Audio Library en data/library/music/.
"""
from __future__ import annotations

import random
from pathlib import Path

from app.pipeline import ffmpeg

# Escalas menores (Hz de la tónica grave)
ROOTS = [55.0, 58.27, 61.74, 65.41, 49.0, 51.91]


def _lfo(gain: float, freq: float, depth: float) -> str:
    """Modulación lenta de volumen (tremolo de ffmpeg no baja de 0,1 Hz)."""
    return f"aeval='val(0)*{gain}*({1 - depth:.2f}+{depth:.2f}*sin(2*PI*{freq:.3f}*t))'"


def generate(out: Path, seconds: int = 75, seed: int = 0) -> Path:
    rnd = random.Random(seed)
    root = rnd.choice(ROOTS)
    fifth, minor3, octave = root * 1.5, root * 1.189, root * 2
    trem = round(rnd.uniform(0.07, 0.15), 3)
    bpm = rnd.choice([52, 56, 60, 64])
    pulse_period = 60 / bpm
    f = (
        f"sine=f={root}:d={seconds}[a];sine=f={fifth}:d={seconds}[b];sine=f={minor3}:d={seconds}[c];"
        f"sine=f={octave * 2.01}:d={seconds}[d];"
        f"anoisesrc=c=brown:d={seconds}:a=0.5[n];"
        f"[a]{_lfo(0.55, trem, 0.25)}[a2];"
        f"[b]{_lfo(0.30, trem * 1.3, 0.3)}[b2];"
        f"[c]{_lfo(0.18, trem * 0.7, 0.4)}[c2];"
        f"[d]{_lfo(0.04, 0.05, 0.45)}[d2];"
        f"[n]lowpass=f=420,highpass=f=60,{_lfo(0.35, 0.03, 0.35)}[n2];"
        f"sine=f={root / 1.0}:d={seconds},volume=1.0,"
        f"aeval='val(0)*(exp(-mod(t\\,{pulse_period:.3f})*9)+0.6*exp(-mod(t-0.22\\,{pulse_period:.3f})*9)*gte(t\\,0.22))'[p];"
        f"[p]lowpass=f=120,volume=0.7[p2];"
        f"[a2][b2][c2][d2][n2][p2]amix=inputs=6:normalize=0,aecho=0.8:0.7:120|370:0.3|0.2,"
        f"afade=t=in:d=3,afade=t=out:st={seconds - 4}:d=4,loudnorm=I=-20:TP=-2[out]"
    )
    ffmpeg.run(["-filter_complex", f, "-map", "[out]", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out)])
    return out
