"""Prueba de punta a punta del comando de guiones con Gemini simulado (sin red)."""
import pytest

from app import settings_store
from app.providers import gemini, llm, stock
from fha import cli, contenido, instalar


@pytest.fixture
def entorno(monkeypatch):
    for n in instalar.SUSTITUCIONES_LLM:
        monkeypatch.setattr(llm, n, getattr(llm, n))
    monkeypatch.setattr(gemini, "WIKI_UA", gemini.WIKI_UA)
    monkeypatch.setattr(gemini, "_retry", gemini._retry)
    monkeypatch.setattr(stock, "WIKI_UA", stock.WIKI_UA)
    monkeypatch.setattr(settings_store, "DEFAULTS", dict(settings_store.DEFAULTS))
    n = {"c": 0}

    def fake_web(system, prompt, kind, video_id, max_tokens=16000):
        return "informe"

    def fake_structured(system, prompt, schema, kind, video_id, max_tokens=16000):
        if kind == "case_struct":
            n["c"] += 1
            nombres = ["Maracanazo", "Milagro de Berna", "Mano de Dios", "Partido de la muerte"]
            return {"candidates": [{"name": nombres[n["c"] - 1], "country": "Uruguay", "year": "1950",
                                    "category": "finales", "why_interesting": "x", "source_urls": []}]}
        if kind == "research_struct":
            return {"case_name": "Historia", "country": "Uruguay", "period": "1950", "summary": "s",
                    "facts": [{"id": f"F{i}", "claim": f"hecho {i}", "sources": ["a", "b"], "independent_sources": 2,
                               "disputed": False} for i in range(6)],
                    "investigation": "gol", "outcome": "campeón", "open_questions": [], "visual_context": "",
                    "sensitivity": "", "suitable": True, "unsuitable_reason": "",
                    "sources": [{"title": "A", "url": "https://a", "publisher": "p"},
                                {"title": "B", "url": "https://b", "publisher": "p"}]}
        if kind == "script":
            palabra = "fútbol " * 27
            return {"hook": "Nadie esperaba aquel final. " + palabra, "context": palabra, "story": palabra,
                    "investigation": palabra, "ending": palabra, "fact_ids_used": ["F1"], "highlight_words": []}
        if kind == "factcheck_struct":
            return {"claims": [{"text": "a", "verdict": "supported", "sources": ["u"], "note": ""}],
                    "graphic_content": False, "misleading": False, "passed": True, "feedback": ""}
        raise AssertionError(kind)

    monkeypatch.setattr(llm, "run_with_web", fake_web)
    monkeypatch.setattr(llm, "structured", fake_structured)
    monkeypatch.setenv("CHANNEL_NAME", "Football History AI")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///x/fha.sqlite")
    monkeypatch.setenv("DATA_DIR", "/tmp/fha-x")


def test_guiones_de_punta_a_punta(entorno, capsys):
    assert cli.main(["guiones", "2"]) == 0
    out = capsys.readouterr().out
    assert out.count("✅") == 2 and "2 de 2 guiones verificados" in out
    assert llm.write_script is contenido.write_script


def test_no_repite_historias(entorno, monkeypatch, capsys):
    original = llm.structured

    def siempre_maracanazo(system, prompt, schema, kind, video_id, max_tokens=16000):
        if kind == "case_struct":
            return {"candidates": [{"name": "Maracanazo", "country": "Brasil", "year": "1950", "category": "f",
                                    "why_interesting": "x", "source_urls": []}]}
        return original(system, prompt, schema, kind, video_id, max_tokens)

    monkeypatch.setattr(llm, "structured", siempre_maracanazo)
    cli.main(["guiones", "2"])
    out = capsys.readouterr().out
    assert out.count("✅") <= 1  # la misma historia nunca se usa dos veces
    assert "ya se habían usado" in out


def test_guiones_se_niega_con_configuracion_del_canal_1(entorno, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///estado/hca.sqlite")
    from fha.seguridad import ConfiguracionCruzada
    with pytest.raises(ConfiguracionCruzada):
        cli.main(["guiones", "1"])


def test_parada_por_tiempo_y_informe(entorno, monkeypatch, tmp_path, capsys):
    informe = tmp_path / "guiones.md"
    monkeypatch.setenv("FHA_INFORME", str(informe))
    monkeypatch.setenv("FHA_LIMITE_MIN", "0")
    cli.main(["guiones", "3"])
    texto = informe.read_text(encoding="utf-8")
    assert "Parada por tiempo antes del guion 1" in texto
    assert "0 de 3 guiones verificados (0 intentados)" in texto
