from types import SimpleNamespace
from unittest import mock

from google.genai import errors

from app.providers import gemini

gemini.MIN_INTERVAL = 0


def _err(code, msg):
    return errors.APIError(code, {"error": {"code": code, "message": msg, "status": "X"}})


def _resp(text, grounded=False):
    chunks = [SimpleNamespace(web=SimpleNamespace(uri="https://ejemplo.org/a", title="Ejemplo", domain="ejemplo.org"))] if grounded else []
    return SimpleNamespace(text=text, usage_metadata=None,
                           candidates=[SimpleNamespace(grounding_metadata=SimpleNamespace(grounding_chunks=chunks))])


def _fake(behaviour):
    calls = []

    def gen(model, contents, config):
        calls.append(model)
        r = behaviour(model, config)
        if isinstance(r, Exception):
            raise r
        return r
    cli = SimpleNamespace(models=SimpleNamespace(generate_content=gen))
    return cli, calls


def test_retired_model_falls_back_to_suggested():
    gemini._dead.clear(); gemini._no_search.clear()

    def b(model, config):
        if model == "gemini-2.5-flash":
            return _err(404, "This model models/gemini-2.5-flash is no longer available to new users. "
                             "Please update your code to use models/gemini-3.5-flash-lite for the latest")
        return _resp('{"ok": true}')
    cli, calls = _fake(b)
    with mock.patch.object(gemini, "client", return_value=cli), \
            mock.patch.object(gemini.settings_store, "get", return_value="gemini-2.5-flash"):
        assert gemini.structured("s", "p", {"type": "object"}, "t", None) == {"ok": True}
    assert calls[:2] == ["gemini-2.5-flash", "gemini-3.5-flash-lite"]


def test_no_free_search_uses_wikipedia():
    gemini._dead.clear(); gemini._no_search.clear()

    def b(model, config):
        if config.tools:
            return _err(429, "Quota exceeded for grounding, limit: 0")
        if "búsquedas" in (config.system_instruction or ""):
            return _resp("es: Crimen de Fuenterrabía\nen: Some case 1900")
        return _resp("Informe basado en documentos.")
    cli, _ = _fake(b)
    with mock.patch.object(gemini, "client", return_value=cli), \
            mock.patch.object(gemini.settings_store, "get", return_value=None), \
            mock.patch.object(gemini, "wiki_search", return_value=["Caso X"]), \
            mock.patch.object(gemini, "wiki_langlinks", return_value=[("fr", "Affaire X")]), \
            mock.patch.object(gemini, "wiki_extract", return_value=("Texto " * 200, "https://es.wikipedia.org/wiki/Caso_X")):
        out = gemini.run_with_web("sistema", "investiga", "research", None)
    assert "Informe basado" in out and "wikipedia.org/wiki/Caso_X" in out


def test_grounded_search_kept():
    gemini._dead.clear(); gemini._no_search.clear()
    cli, _ = _fake(lambda m, c: _resp("Informe", grounded=True))
    with mock.patch.object(gemini, "client", return_value=cli), \
            mock.patch.object(gemini.settings_store, "get", side_effect=lambda k: k == "gemini_google_search" or None):
        out = gemini.run_with_web("s", "p", "k", None)
    assert "Google Search" in out and "ejemplo.org" in out


def test_daily_quota_moves_to_next_model():
    gemini._dead.clear(); gemini._no_search.clear()

    def b(model, config):
        if model == "gemini-3.5-flash-lite":
            return _err(429, "Quota exceeded for metric: generate_content_free_tier_requests, limit: 500, "
                             "description: Generate content requests per day limit exceeded on Free Tier.")
        return _resp('{"ok": 1}')
    cli, calls = _fake(b)
    with mock.patch.object(gemini, "client", return_value=cli), mock.patch.object(gemini, "MIN_INTERVAL", 0), \
            mock.patch.object(gemini.settings_store, "get", return_value=None):
        assert gemini.structured("s", "p", {"type": "object"}, "t", None) == {"ok": 1}
    assert calls == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def test_wikipedia_blocked_uses_url_context():
    import requests
    gemini._dead.clear(); gemini._no_search.clear()

    def b(model, config):
        if config.tools and config.tools[0].url_context is not None:
            r = _resp("Informe leído vía Google.")
            r.candidates[0].url_context_metadata = SimpleNamespace(url_metadata=[
                SimpleNamespace(retrieved_url="https://en.wikipedia.org/wiki/Sodder_children_disappearance",
                                url_retrieval_status="URL_RETRIEVAL_STATUS_SUCCESS")])
            return r
        return _resp("es: Niños Sodder\nen: Sodder children disappearance")
    cli, _ = _fake(b)
    with mock.patch.object(gemini, "client", return_value=cli), \
            mock.patch.object(gemini.settings_store, "get", return_value=None), \
            mock.patch.object(gemini, "wiki_search", side_effect=requests.HTTPError("429")):
        out = gemini.run_with_web("s", "investiga", "research", None)
    assert "vía Google" in out and "Sodder_children_disappearance" in out


def test_overloaded_model_falls_back():
    gemini._dead.clear(); gemini._no_search.clear()

    def b(model, config):
        if model == "gemini-3.5-flash-lite":
            return _err(503, "This model is currently experiencing high demand.")
        return _resp('{"ok": 2}')
    cli, calls = _fake(b)
    with mock.patch.object(gemini, "client", return_value=cli), mock.patch.object(gemini.time, "sleep"), \
            mock.patch.object(gemini.settings_store, "get", return_value=None):
        assert gemini.structured("s", "p", {"type": "object"}, "t", None) == {"ok": 2}
    assert calls[-1] == "gemini-3.1-flash-lite" and "gemini-3.5-flash-lite" not in gemini._dead
