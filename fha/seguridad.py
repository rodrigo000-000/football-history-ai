"""Comprobaciones que impiden que este proceso use datos o credenciales de otro canal."""
from __future__ import annotations

import os

from fha import CHANNEL_NAME

# Nombres que solo usa EXPEDIENTES OLVIDADOS. Si aparecen en la configuración de este proceso,
# algo está mal conectado y se para antes de tocar nada.
MARCAS_CANAL_1 = ("hca.sqlite", "hca.db", "/tmp/hca", "expedientes")


class ConfiguracionCruzada(RuntimeError):
    pass


def comprobar_entorno() -> None:
    nombre = os.environ.get("CHANNEL_NAME", "")
    if nombre != CHANNEL_NAME:
        raise ConfiguracionCruzada(f"CHANNEL_NAME debe ser «{CHANNEL_NAME}» y es «{nombre}»")
    for var in ("DATABASE_URL", "DATA_DIR"):
        val = os.environ.get(var, "").lower()
        if not val:
            raise ConfiguracionCruzada(f"Falta {var}")
        for marca in MARCAS_CANAL_1:
            if marca in val:
                raise ConfiguracionCruzada(f"{var} apunta a datos de EXPEDIENTES OLVIDADOS ({marca})")
