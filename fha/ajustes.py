"""Carga `canal/ajustes.json` (propio de este canal) en los ajustes del motor."""
from __future__ import annotations

import json
from pathlib import Path

from app import settings_store

ROOT = Path(__file__).resolve().parent.parent
AJUSTES = ROOT / "canal" / "ajustes.json"


def cargar(path: Path = AJUSTES) -> dict:
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for k, v in data.items():
        if not k.startswith("_"):
            settings_store.set_value(k, v)
    # En GitHub Actions no hay panel para aprobar: la revisión se hace en YouTube Studio
    settings_store.set_value("require_manual_approval", False)
    return data
