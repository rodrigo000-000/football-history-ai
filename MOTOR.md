# Motor compartido (carpeta `app/`)

La carpeta `app/` es una copia **sin modificar** del motor de producción de
EXPEDIENTES OLVIDADOS (`rodrigo000-000/history-crime-ai`), fijada a la versión:

    87149aa  (9-dic-2026)

Reglas:

- No se edita nada dentro de `app/`. Todo lo propio de FOOTBALL HISTORY AI vive en `fha/` y `canal/`.
- El repositorio del canal 1 solo se **lee**. Nunca se escribe en él desde aquí.
- Actualizar el motor es una decisión explícita: `scripts/actualizar_motor.sh RUTA_CLON VERSION`,
  después `python -m pytest -q`, y un PR propio para revisarlo.
- La prueba `tests/test_fha_motor.py` falla si alguien cambia `app/` sin actualizar la huella de este archivo.

Huella SHA-256 de `app/` (calculada por `python -m fha.cli huella-motor`):

    a11bcb1f51e1febab977874d91fb06ac2fa9514592e2a3451eca726577a9e18a
