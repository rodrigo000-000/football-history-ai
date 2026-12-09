import json

from app import cli, settings_store
from app.db import init_db, session_scope
from app.models import Video


def test_load_ajustes_forces_auto(tmp_path, monkeypatch):
    init_db()
    (tmp_path / "ajustes.json").write_text(json.dumps({"_ayuda": "x", "publish_times": ["20:30"],
                                                       "require_manual_approval": True}), encoding="utf-8")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    cli.load_ajustes()
    assert settings_store.get("publish_times") == ["20:30"]
    assert settings_store.get("require_manual_approval") is False
    assert settings_store.get("_ayuda") is None


def test_write_panel(tmp_path, monkeypatch):
    init_db()
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    with session_scope() as s:
        s.add(Video(status="failed", error="prueba"))
    cli.write_panel()
    md = (tmp_path / "estado" / "PANEL.md").read_text(encoding="utf-8")
    assert "Expedientes Olvidados" in md and "sin conectar" in md and "failed" in md


def test_paginas(tmp_path):
    assert cli.cmd_paginas(str(tmp_path / "p"), "https://ejemplo.github.io/") == 0
    html = (tmp_path / "p" / "privacidad.html").read_text(encoding="utf-8")
    assert "https://ejemplo.github.io/acerca.html" in html
    assert {f.name for f in (tmp_path / "p").iterdir()} == {"index.html", "acerca.html", "privacidad.html", "condiciones.html"}
