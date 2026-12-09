"""Biblioteca de audio reutilizable: música ambiental y efectos de sonido.

Se genera UNA sola vez con ElevenLabs (música con licencia comercial en planes de pago)
y se reutiliza en todos los vídeos. También puedes copiar tus propias pistas con licencia
en data/library/music/ (mp3/wav) y se usarán igual.
"""
from __future__ import annotations

import random
from pathlib import Path

from app import settings_store
from app.config import env
from app.logs import log
from app.pipeline import music_gen
from app.providers import elevenlabs

SFX = {
    "rain": "steady rain on cobblestone street at night, distant thunder, ambience",
    "thunder": "single deep rolling thunder clap, distant",
    "footsteps": "slow leather shoe footsteps on wet pavement, echo",
    "door": "old wooden door creaking open slowly",
    "typewriter": "vintage typewriter typing then carriage return bell",
    "clock": "old pendulum clock ticking in a quiet room",
    "city_1920s": "1920s city street ambience, horse carriages, distant crowd, old car horns",
    "car_night": "vintage car engine driving past on empty road at night",
    "paper": "rustling old paper documents and file folders on a desk",
    "wind": "cold wind howling through empty street at night",
    "crowd": "murmuring crowd in a courtroom, wooden benches",
    "camera_flash": "vintage camera flash bulb pop and film advance",
    "heartbeat_low": "slow low cinematic heartbeat pulse, tense",
    "whoosh": "cinematic dark whoosh transition",
}

MUSIC_PROMPTS = [
    "dark cinematic true crime documentary underscore, low strings drone, sparse piano notes, tension, no drums, 70 bpm",
    "mysterious investigative documentary music, pulsing synth bass, ticking percussion, suspense, minimal",
    "melancholic historical documentary score, cello and ambient pads, slow, reflective, haunting",
    "noir detective atmosphere, muted trumpet, brushed drums, smoky, slow, 1940s mood, instrumental",
]


def sfx_names() -> list[str]:
    return list(SFX.keys())


def sfx_path(name: str) -> Path | None:
    if name not in SFX:
        return None
    d = env().library_dir / "sfx"
    existing = sorted([*d.glob(f"{name}.*"), *d.glob(f"{name}_*.*")])
    if existing:  # efectos que tú hayas copiado (p. ej. de la YouTube Audio Library) o ya generados
        return existing[0]
    p = d / f"{name}.mp3"
    if settings_store.get("audio_source") != "elevenlabs":
        return None
    if not p.exists():
        try:
            elevenlabs.sound_effect(SFX[name], 5.0, p)
        except Exception as exc:  # noqa: BLE001
            log(f"No se pudo generar SFX {name}: {exc}", "warn", step="library")
            return None
    return p


def music_tracks() -> list[Path]:
    d = env().library_dir / "music"
    return sorted([*d.glob("*.mp3"), *d.glob("*.wav")])


def ensure_music() -> None:
    if music_tracks():
        return
    if settings_store.get("audio_source") != "elevenlabs":
        for i in range(6):
            music_gen.generate(env().library_dir / "music" / f"ambient_{i + 1}.mp3", 80, seed=i)
        log("Generadas 6 pistas ambientales por código (gratis)", step="library")
        return
    for i, prompt in enumerate(MUSIC_PROMPTS):
        try:
            elevenlabs.music(prompt, 75, env().library_dir / "music" / f"eleven_{i + 1}.mp3")
            log(f"Pista de música generada: {prompt[:60]}", step="library")
        except Exception as exc:  # noqa: BLE001
            log(f"No se pudo generar música: {exc}", "warn", step="library")


def pick_music(seed: int) -> Path | None:
    tracks = music_tracks()
    if not tracks:
        ensure_music()
        tracks = music_tracks()
    return random.Random(seed).choice(tracks) if tracks else None
