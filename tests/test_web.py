from fastapi.testclient import TestClient

from app.web.main import app

c = TestClient(app)
AUTH = ("admin", "test")


def test_auth_required():
    assert c.get("/").status_code == 401


def test_pages_render():
    for path in ["/", "/videos", "/cases", "/costs", "/settings", "/integrations", "/logs", "/stats"]:
        r = c.get(path, auth=AUTH)
        assert r.status_code == 200, (path, r.text[:500])


def test_settings_save_and_toggle():
    r = c.post("/settings", auth=AUTH, data={"videos_per_day": "2", "publish_times": "13:00, 20:30",
                                              "budget_monthly_usd": "300", "elevenlabs_voice_id": "abc"},
               follow_redirects=False)
    assert r.status_code == 303
    from app import settings_store
    assert settings_store.get("videos_per_day") == 2
    assert settings_store.get("publish_times") == ["13:00", "20:30"]
    before = settings_store.get("automation_enabled")
    c.post("/automation/toggle", auth=AUTH, follow_redirects=False)
    assert settings_store.get("automation_enabled") != before


def test_public_pages_without_login():
    for path in ["/acerca", "/privacidad", "/condiciones"]:
        r = c.get(path)
        assert r.status_code == 200 and "Expedientes Olvidados" in r.text, path
    assert "youtube.upload" in c.get("/privacidad").text
