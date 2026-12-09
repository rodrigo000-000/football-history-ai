# FOOTBALL HISTORY AI

Canal de YouTube automatizado con documentales cortos (≈60 s, 9:16, español de España) sobre la historia del fútbol mundial.

Este repositorio es independiente de EXPEDIENTES OLVIDADOS: tiene sus propios workflows, secretos, ajustes, historial y cuenta de YouTube.

## Estructura

```
app/        motor compartido, copia SIN MODIFICAR del canal 1 (ver MOTOR.md)
fha/        lo propio de este canal: seguridad, estado cifrado, ajustes, comandos
canal/      ajustes.json de este canal (pausa, horario, voz, etiquetas)
estado/     historial cifrado (fha.sqlite.enc) y panel
scripts/    actualizar_motor.sh (copia una versión del motor, solo lectura del canal 1)
tests/      pruebas del motor + pruebas propias (test_fha_*.py)
```

## Aislamiento respecto a EXPEDIENTES OLVIDADOS

- Repositorio, secretos, proyecto de Google Cloud, cuenta de YouTube, historial y workflows propios.
- Grupo de concurrencia `fha-estado` (el canal 1 usa `hca-estado`): nunca se bloquean ni se cancelan entre sí.
- `python -m fha.cli comprobar` para la ejecución si la configuración apunta a datos del canal 1.
- El historial se guarda cifrado: en este repositorio público solo se ve `estado/fha.sqlite.enc`.

## Pruebas

```bash
pip install -r requirements.txt
python -m pytest -q
```
