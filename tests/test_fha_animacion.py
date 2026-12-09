"""Animación sincronizada con la voz: troceo en frases, control de datos y montaje completo de prueba."""
import json
import shutil
from pathlib import Path

import pytest

from app import settings_store
from app.db import session_scope
from app.models import Case, Scene, Video
from app.pipeline import assemble, ffmpeg, orchestrator as orq, subtitles
from app.providers import llm
from fha.animacion import plan, plantillas

FUENTES = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _palabras(texto: str, pausa_cada: int = 7):
    out, t = [], 0.0
    for k, w in enumerate(texto.split()):
        out.append((w, round(t, 2), round(t + 0.3, 2)))
        t += 0.34 + (0.45 if (k + 1) % pausa_cada == 0 else 0.0)
    return out


def test_trocear_cubre_todo_y_corta_en_pausas():
    pal = _palabras(" ".join(f"p{k}" for k in range(120)))
    tramos = plan.trocear(pal)
    assert tramos[0][0] == 0 and tramos[-1][1] == len(pal)
    assert all(a[1] == b[0] for a, b in zip(tramos, tramos[1:]))
    for i, j in tramos[:-1]:
        dur = pal[j - 1][2] - pal[i][1]
        assert plan.DURACION_MIN <= dur <= plan.DURACION_MAX
    # casi todos los cortes caen en una pausa de la voz
    en_pausa = sum(1 for _, j in tramos[:-1] if j % 7 == 0)
    assert en_pausa >= len(tramos[:-1]) * 0.7


def test_numeros_no_verificados_no_salen_en_pantalla():
    verificados = {"31", "0", "2001", "13"}
    s, probs = plan.validar({"plantilla": "marcador", "goles_a": "31", "goles_b": "0", "minuto": "77"},
                            verificados, "acabó treinta y uno a cero")
    assert s["plantilla"] == "marcador" and s["goles_a"] == "31" and s["minuto"] == "" and probs
    s, probs = plan.validar({"plantilla": "cifra", "cifra": "50.000", "unidad": "AFICIONADOS"}, verificados,
                            "llenaron el estadio")
    assert s["plantilla"] == "titular" and not plan.numeros(s["titulo"])
    s, _ = plan.validar({"plantilla": "cifra", "cifra": "100.000"}, {"100000"}, "x")
    assert s["plantilla"] == "cifra" and s["cifra"] == "100.000"


def test_plantilla_desconocida_y_colores_malos():
    s, _ = plan.validar({"plantilla": "inventada", "titulo": "HOLA", "colores_a": ["rojo"]}, set(), "hola")
    assert s["plantilla"] == "titular"
    html = plantillas.pagina({**s, "plantilla": "versus", "equipo_a": "A", "equipo_b": "B", "colores_a": ["rojo"]}, 3,
                             {})
    assert "rojo" not in html and "#C0392B" in html


def test_todas_las_plantillas_generan_html():
    for nombre in plantillas.PLANTILLAS:
        html = plantillas.pagina({"plantilla": nombre, "titulo": "<script>x</script>", "items": ["a", "b"]}, 3, {})
        assert "fijarTiempo" in html and "<script>x</script>" not in html


@pytest.fixture
def motor_restaurable(monkeypatch):
    for mod, attrs in ((orq, ("step_plan_scenes", "step_stock", "step_metadata")), (assemble, ("normalize_clip",)),
                       (subtitles, ("build_ass",))):
        for a in attrs:
            monkeypatch.setattr(mod, a, getattr(mod, a))
    monkeypatch.setattr(orq, "STEPS", list(orq.STEPS))
    monkeypatch.setattr(plan, "_instalado", False)
    monkeypatch.setattr(settings_store, "DEFAULTS", dict(settings_store.DEFAULTS))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="sin ffmpeg")
def test_video_animado_completo(motor_restaurable, monkeypatch, tmp_path):
    pytest.importorskip("playwright")
    plan.instalar()
    assert orq.STEPS[[n for n, _ in orq.STEPS].index("scenes_planned")][1] is orq.step_plan_scenes
    settings_store.set_value("fha_visual", "animacion")
    settings_store.set_value("sfx_enabled", False)
    monkeypatch.setattr(plan, "dir_fuentes", lambda: FUENTES if FUENTES.exists() else tmp_path)

    texto = ("Treinta y uno a cero. Es la mayor goleada de la historia del fútbol. El once de abril de 2001 "
             "Australia recibió a Samoa Americana en Coffs Harbour. Archie Thompson marcó 13 goles aquel día.")
    pal = _palabras(texto, 6)
    voz = tmp_path / "voz.mp3"
    dur = pal[-1][2] + 0.3
    ffmpeg.run(["-f", "lavfi", "-i", f"sine=f=220:d={dur:.2f}", "-ar", "44100", str(voz)])
    script = {"hook": texto, "context": "", "story": "", "investigation": "", "ending": "", "full_text": texto,
              "words": len(texto.split()), "highlight_words": []}
    dossier = {"case_name": "Australia 31-0 Samoa Americana", "country": "Australia", "period": "2001",
               "facts": [{"claim": "Australia ganó 31-0 el 11 de abril de 2001; Thompson marcó 13.", "disputed": False}]}
    with session_scope() as s:
        c = Case(slug="prueba-animacion", name="Prueba", country="AU", year="2001", category="x", dossier=dossier)
        s.add(c)
        s.flush()
        v = Video(status="voiced", case_id=c.id, script=script,
                  voice={"path": str(voz), "duration": dur, "words": [list(w) for w in pal], "engine": "x",
                         "attribution": ""})
        s.add(v)
        s.flush()
        vid = v.id

    def falso(system, prompt, schema, kind, video_id, max_tokens=0):
        n = prompt.count("«") - 1
        tipos = [{"plantilla": "marcador", "goles_a": "31", "goles_b": "0", "siglas_a": "AUS", "siglas_b": "ASA"},
                 {"plantilla": "cifra", "cifra": "13", "unidad": "GOLES"},
                 {"plantilla": "fecha_lugar", "fecha": "11 ABRIL 2001", "lugar": "COFFS HARBOUR"},
                 {"plantilla": "cifra", "cifra": "999", "unidad": "INVENTADO"}]
        return {"escenas": [dict(tipos[k % len(tipos)], n=k + 1) for k in range(n)]}

    monkeypatch.setattr(llm, "structured", falso)
    orq.step_plan_scenes(vid)
    escenas = orq._scenes(vid)
    assert len(escenas) >= 3 and escenas[0].start_s == 0.0
    specs = [json.loads(e.image_prompt) for e in escenas]
    assert all("999" not in json.dumps(sp) for sp in specs)
    orq.step_keyframes(vid)  # modo gratuito → step_stock → animación
    orq.step_assemble(vid)
    v = orq._get(vid)
    final = Path(v.final_path)
    assert final.exists() and abs(ffmpeg.duration(final) - orq._get(vid).scene_plan["total"]) < 0.6
    assert plan.ETIQUETA in (final.parent / "subs.ass").read_text(encoding="utf-8")
