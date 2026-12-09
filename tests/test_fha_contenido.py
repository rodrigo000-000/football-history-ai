"""Pruebas de la fase 3: contenido de fútbol sobre el motor, sin llamar a Gemini."""
import pytest

from app import settings_store
from app.providers import gemini, llm, stock
from fha import contenido, instalar

ORIGINALES = {n: getattr(llm, n) for n in instalar.SUSTITUCIONES_LLM}


@pytest.fixture
def futbol(monkeypatch):
    """Activa el canal de fútbol y lo deshace al terminar, para no contaminar las pruebas del motor."""
    for n in instalar.SUSTITUCIONES_LLM:
        monkeypatch.setattr(llm, n, getattr(llm, n))
    monkeypatch.setattr(gemini, "WIKI_UA", gemini.WIKI_UA)
    monkeypatch.setattr(gemini, "_retry", gemini._retry)
    monkeypatch.setattr(stock, "WIKI_UA", stock.WIKI_UA)
    monkeypatch.setattr(settings_store, "DEFAULTS", dict(settings_store.DEFAULTS))
    instalar.activar()
    yield


def test_activar_sustituye_el_contenido(futbol):
    assert llm.CATEGORIES is contenido.CATEGORIES
    assert llm.write_script is contenido.write_script
    assert "FOOTBALL HISTORY AI" in llm.EDITORIAL_RULES
    assert "FootballHistoryAI" in gemini.WIKI_UA and "Expedientes" not in gemini.WIKI_UA
    assert "FootballHistoryAI" in stock.WIKI_UA["User-Agent"]
    assert "football" in settings_store.DEFAULTS["visual_style"]


def test_sin_activar_el_motor_queda_intacto():
    for n, v in ORIGINALES.items():
        assert getattr(llm, n) is v
    assert "crímenes" in llm.EDITORIAL_RULES


def test_categorias_de_la_lista_de_rodrigo():
    assert len(contenido.CATEGORIES) == 18
    assert len(set(contenido.CATEGORIES)) == 18
    for clave in ("Mundiales", "polémicas arbitrales", "evolución de las reglas", "fútbol español", "estadios"):
        assert any(clave.lower() in c.lower() for c in contenido.CATEGORIES), clave


def _captura(monkeypatch, salida):
    llamadas = []

    def fake_web(system, prompt, kind, video_id, max_tokens=16000):
        llamadas.append(("web", kind, system, prompt))
        return "informe"

    def fake_structured(system, prompt, schema, kind, video_id, max_tokens=16000):
        llamadas.append(("structured", kind, system, prompt, schema))
        return salida

    monkeypatch.setattr(llm, "run_with_web", fake_web)
    monkeypatch.setattr(llm, "structured", fake_structured)
    return llamadas


DOSSIER = {
    "case_name": "Maracanazo", "country": "Brasil", "period": "1950",
    "facts": [{"id": "F1", "claim": "Uruguay ganó 2-1", "sources": ["a", "b"], "independent_sources": 2, "disputed": False},
              {"id": "F2", "claim": "Asistencia récord", "sources": ["a"], "independent_sources": 1, "disputed": True}],
    "investigation": "Gol de Ghiggia", "outcome": "Uruguay campeón", "open_questions": ["cifra de público"],
    "visual_context": "estadio gigante", "sources": [{"title": "W", "url": "https://es.wikipedia.org/wiki/Maracanazo", "publisher": "Wikipedia"}],
}


def test_guion_usa_solo_hechos_y_estructura(monkeypatch):
    llamadas = _captura(monkeypatch, {"hook": "x"})
    contenido.write_script(DOSSIER, 120, 150, "", 1)
    _, kind, system, prompt, schema = llamadas[0]
    assert kind == "script" and schema is llm.SCHEMA_SCRIPT
    assert "F1: Uruguay ganó 2-1" in prompt and "[DISPUTADO]" in prompt
    assert "entre 120 y 150 palabras" in prompt
    assert "MOMENTO MÁS IMPORTANTE" in prompt and "Nadie esperaba" in prompt
    assert "español de España" in system and "Nunca inventes" in system


def test_verificacion_no_pasa_con_afirmaciones_sin_respaldo(monkeypatch):
    _captura(monkeypatch, {"claims": [{"text": "a", "verdict": "unsupported", "sources": [], "note": ""}],
                           "graphic_content": False, "misleading": False, "passed": True, "feedback": ""})
    assert contenido.fact_check("texto", DOSSIER, 1)["passed"] is False


def test_verificacion_pasa_si_todo_respaldado(monkeypatch):
    _captura(monkeypatch, {"claims": [{"text": "a", "verdict": "supported", "sources": ["u"], "note": ""}],
                           "graphic_content": False, "misleading": False, "passed": True, "feedback": ""})
    assert contenido.fact_check("texto", DOSSIER, 1)["passed"] is True


def test_propuestas_excluyen_historias_usadas(monkeypatch):
    llamadas = _captura(monkeypatch, {"candidates": []})
    contenido.propose_cases("finales inolvidables", ["Maracanazo", "Milagro de Berna"])
    web = llamadas[0]
    assert "- Maracanazo" in web[3] and "- Milagro de Berna" in web[3]
    assert "finales inolvidables" in web[3]


def test_escenas_sin_personas_reales_ni_retransmisiones(monkeypatch):
    llamadas = _captura(monkeypatch, {"scenes": []})
    sc = {k: "t" for k in ("hook", "context", "story", "investigation", "ending")}
    contenido.plan_scenes(sc, DOSSIER, 12, "style", ["whoosh"], 1)
    prompt = llamadas[0][3]
    assert "NEVER depicted or named" in prompt and "No broadcast footage" in prompt
    assert "stadium crowd cheering" in prompt


def test_metadatos_con_hashtags_del_canal(monkeypatch):
    llamadas = _captura(monkeypatch, {})
    contenido.make_metadata("texto", DOSSIER, "tagline", 1)
    assert "#HistoriaDelFútbol" in llamadas[0][3]


class _Err(Exception):
    pass


def _api_error(code, msg="x"):
    from google.genai import errors
    e = errors.APIError.__new__(errors.APIError)
    Exception.__init__(e, msg)
    e.code = code
    return e


def test_saturacion_503_pasa_rapido_al_siguiente_modelo(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)
    n = {"c": 0}

    def falla():
        n["c"] += 1
        raise _api_error(503)

    from google.genai import errors
    with pytest.raises(errors.APIError):
        instalar._retry_rapido(falla)
    assert n["c"] == 2  # un reintento corto y se cede al siguiente modelo


def test_limite_por_minuto_429_espera_y_reintenta(monkeypatch):
    import time
    esperas = []
    monkeypatch.setattr(time, "sleep", esperas.append)
    n = {"c": 0}

    def dos_429():
        n["c"] += 1
        if n["c"] < 3:
            raise _api_error(429, "rate limit per minute")
        return "ok"

    assert instalar._retry_rapido(dos_429) == "ok" and esperas == [15, 30]


def test_429_diario_no_espera(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: pytest.fail("no debe esperar"))
    from google.genai import errors

    def diario():
        raise _api_error(429, "Quota exceeded per day")

    with pytest.raises(errors.APIError):
        instalar._retry_rapido(diario)


def test_investigacion_pide_muchos_datos_con_todas_sus_fuentes(monkeypatch):
    llamadas = _captura(monkeypatch, {})
    contenido.research_case({"name": "Maracanazo", "country": "Brasil", "year": "1950"}, 1)
    assert "entre 12 y 20 datos" in llamadas[0][3]
    assert "independent_sources = número de URLs distintas" in llamadas[1][3]


def test_activar_cambia_reintentos(futbol):
    assert gemini._retry is instalar._retry_rapido
