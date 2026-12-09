"""fal.ai: fotograma clave (FLUX.2 Pro, 9:16) + clip con movimiento real (imagen->vídeo).

Partimos de una imagen generada para: fijar el encuadre vertical 9:16, la estética y la
continuidad de personajes; luego el modelo de vídeo anima personajes y cámara.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import fal_client
import requests

from app import budget, settings_store
from app.config import env


def _ensure_key() -> None:
    if not env().fal_key:
        raise RuntimeError("Falta FAL_KEY")
    os.environ["FAL_KEY"] = env().fal_key


def _download(url: str, path: Path) -> Path:
    with requests.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    return path


def keyframe(prompt: str, out_path: Path, video_id: int, seed: int | None = None) -> tuple[str, Path]:
    _ensure_key()
    cfg = settings_store.get_all()
    budget.ensure_budget(cfg["price_image_usd"])
    args: dict[str, Any] = {
        "prompt": prompt,
        "image_size": {"width": 1080, "height": 1920},
        "output_format": "jpeg",
        "safety_tolerance": "2",
    }
    if seed is not None:
        args["seed"] = seed
    res = fal_client.subscribe(cfg["image_endpoint"], arguments=args)
    url = res["images"][0]["url"]
    budget.record("fal", "keyframe", cfg["price_image_usd"], units=1, video_id=video_id, detail=cfg["image_endpoint"])
    return url, _download(url, out_path)


def _fill(template: Any, values: dict[str, Any]) -> Any:
    if isinstance(template, dict):
        return {k: _fill(v, values) for k, v in template.items()}
    if isinstance(template, list):
        return [_fill(v, values) for v in template]
    if isinstance(template, str) and template.startswith("{") and template.endswith("}"):
        return values.get(template[1:-1], template)
    return template


def pick_duration(seconds_needed: float, allowed: list[int]) -> int:
    """Menor duración admitida que cubra lo necesario; se aceptan clips hasta un 20 % más cortos
    porque el montaje los ralentiza ligeramente (evita pagar 10 s cuando bastan 5)."""
    for d in sorted(allowed):
        if d * 1.2 >= seconds_needed:
            return d
    return max(allowed)


def animate(image_url: str, motion_prompt: str, seconds: float, out_path: Path, video_id: int) -> tuple[str, Path, str]:
    _ensure_key()
    prov = settings_store.video_provider()
    dur = pick_duration(seconds, prov["allowed_durations"])
    est = dur * prov["usd_per_second"]
    budget.ensure_budget(est)
    args = _fill(prov["params"], {
        "prompt": motion_prompt,
        "image_url": image_url,
        "duration_str": str(dur),
        "duration_num": dur,
    })
    res = fal_client.subscribe(prov["endpoint"], arguments=args)
    url = res["video"]["url"]
    budget.record("fal", "clip", est, units=dur, video_id=video_id, detail=prov["endpoint"])
    return url, _download(url, out_path), prov["endpoint"]
