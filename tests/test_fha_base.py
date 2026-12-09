"""Pruebas de la capa propia de FOOTBALL HISTORY AI (fase 2)."""
import json
import re
from pathlib import Path

import pytest

from fha import CHANNEL_NAME, ajustes, estado, seguridad
from fha.cli import huella_motor

ROOT = Path(__file__).resolve().parent.parent


def test_motor_sin_modificar():
    m = re.search(r"\b([0-9a-f]{64})\b", (ROOT / "MOTOR.md").read_text(encoding="utf-8"))
    assert m, "MOTOR.md debe contener la huella de app/"
    assert huella_motor() == m.group(1), "app/ ha cambiado: el motor compartido no se edita (ver MOTOR.md)"


def test_estado_cifrado_ida_y_vuelta(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "una frase secreta de prueba bastante larga")
    plano, cif = tmp_path / "fha.sqlite", tmp_path / "fha.sqlite.enc"
    assert estado.descifrar(plano, cif) is False  # primera ejecución
    plano.write_bytes(b"SQLite format 3\0datos")
    assert estado.cifrar(plano, cif)
    assert b"SQLite" not in cif.read_bytes()
    plano.unlink()
    assert estado.descifrar(plano, cif)
    assert plano.read_bytes() == b"SQLite format 3\0datos"


def test_estado_con_otra_clave_falla(tmp_path, monkeypatch):
    plano, cif = tmp_path / "a", tmp_path / "a.enc"
    plano.write_bytes(b"x")
    monkeypatch.setenv("SECRET_KEY", "clave-uno-suficientemente-larga")
    estado.cifrar(plano, cif)
    monkeypatch.setenv("SECRET_KEY", "clave-dos-suficientemente-larga")
    with pytest.raises(RuntimeError):
        estado.descifrar(plano, cif)


def _entorno(monkeypatch, nombre=CHANNEL_NAME, db="sqlite:///estado/fha.sqlite", data="/tmp/fha"):
    monkeypatch.setenv("CHANNEL_NAME", nombre)
    monkeypatch.setenv("DATABASE_URL", db)
    monkeypatch.setenv("DATA_DIR", data)


def test_entorno_correcto(monkeypatch):
    _entorno(monkeypatch)
    seguridad.comprobar_entorno()


@pytest.mark.parametrize("kw", [
    {"nombre": "Expedientes Olvidados"},
    {"db": "sqlite:///estado/hca.sqlite"},
    {"data": "/tmp/hca"},
    {"db": ""},
])
def test_entorno_del_canal_1_se_rechaza(monkeypatch, kw):
    _entorno(monkeypatch, **kw)
    with pytest.raises(seguridad.ConfiguracionCruzada):
        seguridad.comprobar_entorno()


def test_ajustes_del_canal():
    data = json.loads((ROOT / "canal" / "ajustes.json").read_text(encoding="utf-8"))
    assert data["automation_enabled"] is True  # fase 9: programación diaria activa
    assert data["edge_voice"] == "es-ES-AlvaroNeural"
    assert data["publish_times"] != ["19:00"]
    from app import settings_store
    ajustes.cargar()
    assert settings_store.get("youtube_category_id") == "17"
    assert "Football History AI" in settings_store.get("channel_tagline")
