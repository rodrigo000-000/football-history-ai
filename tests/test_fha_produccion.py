"""Pruebas de las fases 4-6: estilo, música y efectos, protección de canal y comandos de producción."""
from pathlib import Path

import pytest

from app import settings_store
from app.pipeline import assemble, ffmpeg, library, music_gen, subtitles
from app.providers import gemini, llm, stock, youtube
from fha import cli, estilo, instalar, publicacion


@pytest.fixture
def motor_restaurable(monkeypatch):
    for mod, attrs in ((subtitles, ("WHITE", "YELLOW", "RED", "FONT")), (library, ("SFX",)),
                       (music_gen, ("generate",)), (youtube, ("upload",)), (gemini, ("WIKI_UA", "_retry")),
                       (stock, ("WIKI_UA",))):
        for a in attrs:
            monkeypatch.setattr(mod, a, getattr(mod, a))
    monkeypatch.setattr(assemble, "GRADES", dict(assemble.GRADES))
    for n in instalar.SUSTITUCIONES_LLM:
        monkeypatch.setattr(llm, n, getattr(llm, n))
    monkeypatch.setattr(settings_store, "DEFAULTS", dict(settings_store.DEFAULTS))
    from app import cli as motor
    monkeypatch.setattr(motor, "load_ajustes", motor.load_ajustes)
    monkeypatch.setattr(motor, "write_panel", motor.write_panel)


def test_musica_epica_y_efectos(tmp_path):
    m = estilo.musica_epica(tmp_path / "m.mp3", seconds=8, seed=1)
    assert 7 < ffmpeg.duration(m) < 9
    estilo.preparar_biblioteca(tmp_path)
    for nombre in estilo.SFX:
        f = tmp_path / "sfx" / f"{nombre}.mp3"
        assert f.exists() and ffmpeg.duration(f) > 0.5, nombre


def test_estilo_se_aplica(motor_restaurable, tmp_path):
    estilo.aplicar()
    assert subtitles.FONT == "Oswald" and subtitles.RED == estilo.VERDE and subtitles.YELLOW == estilo.DORADO
    assert library.sfx_names() == list(estilo.SFX)
    assert music_gen.generate is estilo.musica_epica
    assert assemble.GRADES["noir"] == estilo.GRADO_DEPORTE
    out = tmp_path / "s.ass"
    subtitles.build_ass([subtitles.Word("Maracaná", 0, 0.5), subtitles.Word("1950", 0.5, 1)], ["1950"], out,
                        font=subtitles.FONT, total_duration=2, label="Imágenes ilustrativas")
    txt = out.read_text(encoding="utf-8")
    assert "Style: Sub,Oswald" in txt and estilo.VERDE in txt and estilo.DORADO in txt


class _Yt:
    def __init__(self, cid, title):
        self.r = {"items": [{"id": cid, "snippet": {"title": title}}]}

    def channels(self):
        return self

    def list(self, **kw):
        return self

    def execute(self):
        return self.r


def test_no_sube_a_expedientes(motor_restaurable, monkeypatch):
    monkeypatch.setattr(youtube, "service", lambda: _Yt("UC1", "Expedientes Olvidados"))
    subidas = []
    monkeypatch.setattr(youtube, "upload", lambda *a, **k: subidas.append(a) or "vid")
    publicacion.aplicar()
    with pytest.raises(publicacion.CanalEquivocado):
        youtube.upload(Path("x.mp4"), {}, None)
    assert subidas == []


def test_no_sube_si_el_token_es_de_otro_canal(motor_restaurable, monkeypatch):
    settings_store.set_value("fha_canal_id", "UC_FUTBOL")
    monkeypatch.setattr(youtube, "service", lambda: _Yt("UC_OTRO", "Otro canal"))
    monkeypatch.setattr(youtube, "upload", lambda *a, **k: "vid")
    publicacion.aplicar()
    with pytest.raises(publicacion.CanalEquivocado):
        youtube.upload(Path("x.mp4"), {}, None)
    monkeypatch.setattr(youtube, "service", lambda: _Yt("UC_FUTBOL", "Football History AI"))
    assert youtube.upload(Path("x.mp4"), {}, None) == "vid"
    settings_store.set_value("fha_canal_id", "")


def test_panel_del_canal(motor_restaurable, monkeypatch):
    monkeypatch.setenv("CHANNEL_NAME", "Football History AI")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x/fha.sqlite")
    monkeypatch.setenv("DATA_DIR", "/tmp/fha-x")
    monkeypatch.setattr(youtube, "connected_channel", lambda: None)
    panel = cli.ROOT / "estado" / "PANEL.md"
    antes = panel.read_text(encoding="utf-8") if panel.exists() else None
    try:
        assert cli.main(["panel"]) == 0
        txt = panel.read_text(encoding="utf-8")
        assert "`canal/ajustes.json`" in txt and "`ajustes.json`" not in txt.replace("`canal/ajustes.json`", "")
    finally:
        if antes is None:
            panel.unlink(missing_ok=True)
        else:
            panel.write_text(antes, encoding="utf-8")


def test_programado_respeta_la_pausa(motor_restaurable, monkeypatch, tmp_path):
    """Si se pone automation_enabled=false en canal/ajustes.json, la ejecución diaria no produce."""
    from app import cli as motor
    from fha import ajustes
    pausa = tmp_path / "ajustes.json"
    pausa.write_text('{"automation_enabled": false}', encoding="utf-8")
    monkeypatch.setattr(ajustes, "AJUSTES", pausa)
    monkeypatch.setattr(ajustes.cargar, "__defaults__", (pausa,))
    cli.preparar_motor(manual=False)
    motor.load_ajustes()
    assert settings_store.get("automation_enabled") is False


def test_manual_produce_aunque_este_en_pausa(motor_restaurable):
    from app import cli as motor
    cli.preparar_motor(manual=True)
    motor.load_ajustes()
    assert settings_store.get("automation_enabled") is True


def test_workflows_del_canal_2_aislados():
    wf = cli.ROOT / ".github" / "workflows"
    for f in ("producir.yml", "conectar-youtube.yml"):
        t = (wf / f).read_text(encoding="utf-8")
        assert "group: fha-estado" in t and "hca" not in t.lower().replace("hca-estado", "")
        assert "CHANNEL_NAME: Football History AI" in t
        assert "python -m fha.cli comprobar" in t
    assert "fha-data-" in (wf / "producir.yml").read_text(encoding="utf-8")


def test_conectar_no_necesita_ffmpeg(motor_restaurable, monkeypatch):
    """La conexión con YouTube se ejecuta sin ffmpeg instalado: no debe generar música ni efectos."""
    monkeypatch.setattr(estilo, "aplicar", lambda: pytest.fail("no debe preparar el estilo"))
    cli.preparar_motor(manual=True, produccion=False)
