from app import budget, settings_store
from app.pipeline import qc


def test_text_checks():
    ok = " ".join(["palabra"] * 130)
    assert qc.text_checks(ok, "El misterio del caso que nadie resolvió", 120, 150) == []
    bad = qc.text_checks("Hola, hoy vamos a ver sangre " + ok, "Imágenes reales del crimen", 120, 150)
    assert any("gráfico" in p for p in bad) and any("engañoso" in p for p in bad) and any("introducción" in p for p in bad)


def test_budget_guard():
    settings_store.set_value("budget_daily_usd", 1.0)
    settings_store.set_value("budget_monthly_usd", 100.0)
    budget.record("fal", "clip", 0.8)
    budget.ensure_budget(0.1)
    try:
        budget.ensure_budget(0.5)
        raise AssertionError("debería haber saltado el límite")
    except budget.BudgetExceeded:
        pass
    settings_store.set_value("budget_daily_usd", 15.0)


def test_estimate_and_provider():
    assert settings_store.video_provider()["endpoint"].startswith("fal-ai/kling-video")
    assert budget.estimate_video_cost() == 0.0  # modo gratuito por defecto
    budget.ensure_budget(0.0)  # el modo gratis nunca se bloquea
    settings_store.set_value("visual_mode", "ai")
    est = budget.estimate_video_cost()
    settings_store.set_value("visual_mode", "stock")
    assert 4 < est < 10, est


def test_zero_budget_blocks_paid():
    settings_store.set_value("budget_daily_usd", 0.0)
    try:
        budget.ensure_budget(0.01)
        raise AssertionError("con presupuesto 0 no debe permitirse gasto")
    except budget.BudgetExceeded:
        pass
    settings_store.set_value("budget_daily_usd", 15.0)
