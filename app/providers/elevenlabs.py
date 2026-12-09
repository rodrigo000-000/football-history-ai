"""ElevenLabs: narración con marcas de tiempo por carácter (para subtítulos exactos),
efectos de sonido y música (biblioteca generada una sola vez y reutilizada)."""
from __future__ import annotations

import base64
from pathlib import Path

import requests

from app import budget, settings_store
from app.config import env

API = "https://api.elevenlabs.io"


def _headers() -> dict:
    key = env().elevenlabs_api_key
    if not key:
        raise RuntimeError("Falta ELEVENLABS_API_KEY")
    return {"xi-api-key": key, "Content-Type": "application/json"}


def tts_with_timestamps(text: str, out_path: Path, video_id: int) -> dict:
    cfg = settings_store.get_all()
    voice_id = cfg["elevenlabs_voice_id"]
    if not voice_id:
        raise RuntimeError("Configura el ID de voz de ElevenLabs en el panel (Ajustes)")
    est = 0.0 if cfg["elevenlabs_plan"] == "free" else len(text) / 1000 * cfg["price_tts_per_1k_chars"]
    budget.ensure_budget(est)
    body = {
        "text": text,
        "model_id": cfg["elevenlabs_model_id"],
        "voice_settings": {
            "stability": cfg["elevenlabs_stability"],
            "similarity_boost": cfg["elevenlabs_similarity"],
            "style": cfg["elevenlabs_style"],
            "use_speaker_boost": True,
            "speed": cfg["elevenlabs_speed"],
        },
    }
    if cfg["elevenlabs_model_id"] != "eleven_multilingual_v2":
        body["language_code"] = "es"
    r = requests.post(
        f"{API}/v1/text-to-speech/{voice_id}/with-timestamps",
        params={"output_format": "mp3_44100_192"},
        headers=_headers(), json=body, timeout=300,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs TTS {r.status_code}: {r.text[:500]}")
    data = r.json()
    out_path.write_bytes(base64.b64decode(data["audio_base64"]))
    budget.record("elevenlabs", "tts", est, units=len(text), video_id=video_id,
                  detail=f"voice={voice_id} model={cfg['elevenlabs_model_id']}")
    return data.get("alignment") or data.get("normalized_alignment") or {}


def sound_effect(prompt: str, seconds: float, out_path: Path) -> Path:
    budget.ensure_budget(0.1)
    r = requests.post(
        f"{API}/v1/sound-generation",
        headers=_headers(),
        json={"text": prompt, "duration_seconds": seconds, "prompt_influence": 0.5},
        timeout=180,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs SFX {r.status_code}: {r.text[:300]}")
    out_path.write_bytes(r.content)
    # ElevenLabs cobra efectos por créditos del plan; se registra una estimación.
    budget.record("elevenlabs", "sfx", 0.02 * seconds, units=seconds, detail=prompt)
    return out_path


def music(prompt: str, seconds: int, out_path: Path) -> Path:
    budget.ensure_budget(0.5)
    r = requests.post(
        f"{API}/v1/music",
        headers=_headers(),
        json={"prompt": prompt, "music_length_ms": seconds * 1000, "force_instrumental": True},
        timeout=600,
    )
    if r.status_code >= 400:
        raise RuntimeError(f"ElevenLabs Music {r.status_code}: {r.text[:300]}")
    out_path.write_bytes(r.content)
    budget.record("elevenlabs", "music", 0.5, units=seconds, detail=prompt)
    return out_path


def subscription() -> dict:
    r = requests.get(f"{API}/v1/user/subscription", headers=_headers(), timeout=30)
    r.raise_for_status()
    return r.json()


def list_voices() -> list[dict]:
    r = requests.get(f"{API}/v1/voices", headers=_headers(), timeout=30)
    r.raise_for_status()
    return [{"voice_id": v["voice_id"], "name": v["name"], "labels": v.get("labels", {})} for v in r.json().get("voices", [])]
