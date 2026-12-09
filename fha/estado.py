"""Estado del canal (base de datos SQLite) guardado CIFRADO en el repositorio público.

En el repositorio solo se sube `estado/fha.sqlite.enc`. Se descifra al empezar cada ejecución
y se vuelve a cifrar al terminar, con la SECRET_KEY de los GitHub Secrets de este repositorio.
"""
from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

ROOT = Path(__file__).resolve().parent.parent
PLANO = ROOT / "estado" / "fha.sqlite"
CIFRADO = ROOT / "estado" / "fha.sqlite.enc"


def _fernet() -> Fernet:
    key = os.environ.get("SECRET_KEY", "")
    if not key:
        raise RuntimeError("Falta SECRET_KEY")
    try:
        return Fernet(key.encode())
    except ValueError:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def descifrar(plano: Path = PLANO, cifrado: Path = CIFRADO) -> bool:
    """Devuelve False si aún no hay estado guardado (primera ejecución)."""
    if not cifrado.exists():
        return False
    try:
        plano.write_bytes(_fernet().decrypt(cifrado.read_bytes()))
    except InvalidToken as exc:
        raise RuntimeError("No se pudo descifrar el estado: ¿ha cambiado SECRET_KEY?") from exc
    return True


def cifrar(plano: Path = PLANO, cifrado: Path = CIFRADO) -> bool:
    if not plano.exists():
        return False
    cifrado.write_bytes(_fernet().encrypt(plano.read_bytes()))
    return True
