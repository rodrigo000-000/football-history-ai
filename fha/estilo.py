"""Identidad audiovisual de FOOTBALL HISTORY AI (fase 4).

Todo se aplica solo dentro del proceso del canal 2, sobre el motor sin modificar:
- Paleta deportiva: verde césped (#2ECC71), dorado (#D4AF37) y blanco.
- Tipografía de subtítulos: Oswald (condensada, deportiva). Montserrat se mantiene para la portada.
- Etalonaje vivo y contrastado para el metraje moderno; blanco y negro / color lavado para épocas antiguas.
- Música épica y efectos deportivos generados por código (0 €, sin derechos de terceros).
"""
from __future__ import annotations

import random
from pathlib import Path

from app.pipeline import ffmpeg

# Colores ASS (&HAABBGGRR&)
BLANCO = "&H00FFFFFF&"
DORADO = "&H0037AFD4&"   # palabra que se está diciendo
VERDE = "&H0071CC2E&"    # palabras clave (nombres, años, resultados)

FUENTE_SUBTITULOS = "Oswald"

GRADO_DEPORTE = ["eq=saturation=1.12:contrast=1.10:brightness=-0.01",
                 "colorbalance=gm=0.04:rh=0.05:bh=-0.04", "noise=alls=5:allf=t", "vignette=PI/6"]

SFX = {
    "whoosh": "transición rápida",
    "impact": "golpe grave cinematográfico",
    "crowd_roar": "rugido de grada",
    "whistle": "silbato de árbitro",
    "heartbeat_low": "latido tenso",
}

# Tónicas (Hz) en tonalidad mayor: épico y luminoso en lugar de oscuro
TONICAS = [65.41, 73.42, 82.41, 87.31, 98.0]


def musica_epica(out: Path, seconds: int = 80, seed: int = 0) -> Path:
    """Himno instrumental sencillo: acorde mayor sostenido + bombo y palmada a ~110 ppm + aire."""
    rnd = random.Random(seed)
    root = rnd.choice(TONICAS)
    third, fifth, octave = root * 1.26, root * 1.5, root * 2
    bpm = rnd.choice([104, 110, 116, 120])
    beat = 60 / bpm
    f = (
        f"sine=f={root}:d={seconds}[a];sine=f={third}:d={seconds}[b];sine=f={fifth}:d={seconds}[c];"
        f"sine=f={octave}:d={seconds}[d];sine=f={octave * 1.5}:d={seconds}[e];"
        f"[a]volume=0.45[a2];[b]volume=0.25[b2];[c]volume=0.28[c2];"
        f"[d]aeval='val(0)*0.18*(0.7+0.3*sin(2*PI*{1 / (beat * 8):.4f}*t))'[d2];"
        f"[e]aeval='val(0)*0.06*(0.5+0.5*sin(2*PI*{1 / (beat * 16):.4f}*t))'[e2];"
        # bombo en cada pulso
        f"sine=f=55:d={seconds},aeval='val(0)*1.6*exp(-mod(t\\,{beat:.4f})*14)'[k];"
        # palmada en los tiempos 2 y 4
        f"anoisesrc=c=white:d={seconds}:a=0.6,highpass=f=1200,"
        f"aeval='val(0)*exp(-mod(t-{beat:.4f}\\,{2 * beat:.4f})*30)*gte(t\\,{beat:.4f})'[s];"
        f"anoisesrc=c=pink:d={seconds}:a=0.2,lowpass=f=900,volume=0.25[n];"
        f"[a2][b2][c2][d2][e2][k][s][n]amix=inputs=8:normalize=0,aecho=0.8:0.6:90|240:0.25|0.15,"
        f"afade=t=in:d=2,afade=t=out:st={seconds - 4}:d=4,loudnorm=I=-18:TP=-2[out]"
    )
    ffmpeg.run(["-filter_complex", f, "-map", "[out]", "-ar", "44100", "-ac", "2", "-b:a", "192k", str(out)])
    return out


def _sfx(nombre: str, out: Path) -> Path:
    filtros = {
        "whoosh": "anoisesrc=c=pink:d=1.2:a=0.9,highpass=f=300,lowpass=f=5000,"
                  "aeval='val(0)*sin(PI*t/1.2)^2',afade=t=out:st=0.9:d=0.3",
        "impact": "sine=f=48:d=2,aeval='val(0)*1.5*exp(-t*3)',lowpass=f=160,"
                  "aecho=0.8:0.7:60|140:0.4|0.25",
        "crowd_roar": "anoisesrc=c=pink:d=4:a=0.8,bandpass=f=700:w=900,"
                      "aeval='val(0)*(0.6+0.4*sin(2*PI*0.7*t))*min(t\\,1)',afade=t=out:st=3:d=1",
        "whistle": "sine=f=2900:d=0.9,aeval='val(0)*0.5*(0.8+0.2*sin(2*PI*28*t))',afade=t=out:st=0.75:d=0.15",
        "heartbeat_low": "sine=f=50:d=3,aeval='val(0)*(exp(-mod(t\\,0.9)*12)+0.6*exp(-mod(t-0.25\\,0.9)*12)"
                         "*gte(t\\,0.25))',lowpass=f=120",
    }
    ffmpeg.run(["-f", "lavfi", "-i", filtros[nombre], "-ar", "44100", "-ac", "2", "-b:a", "160k", str(out)])
    return out


def preparar_biblioteca(library_dir: Path) -> None:
    """Crea (una vez) los efectos del canal. La música se genera al primer uso con musica_epica."""
    d = library_dir / "sfx"
    d.mkdir(parents=True, exist_ok=True)
    for nombre in SFX:
        if not any(d.glob(f"{nombre}.*")):
            _sfx(nombre, d / f"{nombre}.mp3")


def aplicar() -> None:
    from app.config import env
    from app.pipeline import assemble, library, music_gen, subtitles

    for mod, attrs in ((subtitles, ("WHITE", "YELLOW", "RED", "FONT")), (assemble, ("GRADES",)),
                       (library, ("SFX",)), (music_gen, ("generate",))):
        for a in attrs:
            if not hasattr(mod, a):
                raise RuntimeError(f"El motor ya no tiene {mod.__name__}.{a}: revisa fha/estilo.py")
    subtitles.WHITE, subtitles.YELLOW, subtitles.RED = BLANCO, DORADO, VERDE
    subtitles.FONT = FUENTE_SUBTITULOS
    assemble.GRADES["noir"] = GRADO_DEPORTE  # metraje moderno: vivo y contrastado
    library.SFX = dict(SFX)
    music_gen.generate = musica_epica
    preparar_biblioteca(env().library_dir)
