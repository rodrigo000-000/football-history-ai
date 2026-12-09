"""Comandos de FOOTBALL HISTORY AI.

  python -m fha.cli comprobar        verifica que la configuración es de este canal y no del otro
  python -m fha.cli descifrar        recupera el estado cifrado al empezar una ejecución
  python -m fha.cli cifrar           guarda el estado cifrado al terminar
  python -m fha.cli huella-motor     huella SHA-256 de app/ (ver MOTOR.md)
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def huella_motor() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "app").rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            h.update(p.relative_to(ROOT).as_posix().encode())
            h.update(b"\0")
            h.update(p.read_bytes())
    return h.hexdigest()


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "huella-motor":
        print(huella_motor())
        return 0
    from fha import estado, seguridad

    if cmd == "comprobar":
        seguridad.comprobar_entorno()
        print("Configuración correcta: FOOTBALL HISTORY AI")
        return 0
    if cmd == "descifrar":
        seguridad.comprobar_entorno()
        print("Estado recuperado" if estado.descifrar() else "Sin estado previo: primera ejecución")
        return 0
    if cmd == "cifrar":
        print("Estado guardado cifrado" if estado.cifrar() else "No hay estado que guardar")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
