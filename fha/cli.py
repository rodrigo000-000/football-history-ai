"""Comandos de FOOTBALL HISTORY AI.

  python -m fha.cli comprobar        verifica que la configuración es de este canal y no del otro
  python -m fha.cli descifrar        recupera el estado cifrado al empezar una ejecución
  python -m fha.cli cifrar           guarda el estado cifrado al terminar
  python -m fha.cli huella-motor     huella SHA-256 de app/ (ver MOTOR.md)
  python -m fha.cli guiones N        prueba: investiga y escribe N guiones verificados, sin producir ni publicar
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def huella_motor() -> str:
    h = hashlib.sha256()
    for p in sorted((ROOT / "app").rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
            h.update(p.relative_to(ROOT).as_posix().encode())
            h.update(b"\0")
            h.update(p.read_bytes())
    return h.hexdigest()


def resumen(md: str) -> None:
    """Escribe en pantalla, en el resumen de la ejecución y en un archivo que se descarga al final.
    Se escribe al momento, para no perder nada si la ejecución se corta."""
    import os

    print(md, flush=True)
    for ruta in (os.environ.get("GITHUB_STEP_SUMMARY"), os.environ.get("FHA_INFORME")):
        if ruta:
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(md + "\n")


def cmd_guiones(n: int) -> int:
    """Fase 3: pasos de selección, investigación, guion y verificación del motor, con el contenido de fútbol."""
    from app.db import init_db, session_scope
    from app.models import Case, Video
    from app.pipeline import orchestrator as orq
    from fha import ajustes, instalar

    instalar.activar()
    init_db()
    ajustes.cargar()
    import os
    import time

    limite = time.monotonic() + float(os.environ.get("FHA_LIMITE_MIN", "45")) * 60
    ok = 0
    hechos = 0
    resumen(f"# Prueba de guiones · Football History AI\n")
    for i in range(n):
        if time.monotonic() > limite:
            resumen(f"\n⏱️ Parada por tiempo antes del guion {i + 1}, para no superar el límite de la ejecución.")
            break
        hechos = i + 1
        with session_scope() as s:
            v = Video(status="pending")
            s.add(v)
            s.flush()
            vid = v.id
        error = ""
        for _ in range(orq.MAX_CASE_TRIES):
            try:
                if orq._get(vid).case_id is None:
                    orq.step_select_case(vid)
                orq.step_research(vid)
                orq.step_script_and_check(vid)
                error = ""
                break
            except orq._CaseRejected as exc:
                orq._reject_case(vid, str(exc))
                error = str(exc)
            except Exception as exc:  # noqa: BLE001
                error = f"{type(exc).__name__}: {exc}"
                break
        with session_scope() as s:
            v = s.get(Video, vid)
            case = s.get(Case, v.case_id) if v.case_id else None
            if error or not v.script or not case:
                resumen(f"## {i + 1}. ❌ Sin guion\n\n{error[:600]}\n")
                continue
            ok += 1
            d, sc, fc = case.dossier, v.script, v.fact_check
            fuentes = "\n".join(f"- [{x['title']}]({x['url']})" for x in d["sources"])
            resumen(f"## {i + 1}. ✅ {d['case_name']} ({d['country']}, {d['period']})\n\n"
                    f"**Gancho:** {sc['hook']}\n\n**Contexto:** {sc['context']}\n\n**Desarrollo:** {sc['story']}\n\n"
                    f"**Momento clave:** {sc['investigation']}\n\n**Desenlace:** {sc['ending']}\n\n"
                    f"_{sc['words']} palabras · {len(fc['claims'])} afirmaciones verificadas · "
                    f"{len(d['facts'])} hechos en la investigación_\n\n**Fuentes:**\n{fuentes}\n")
    resumen(f"\n**Resultado:** {ok} de {n} guiones verificados ({hechos} intentados).")
    return 0 if ok == n else 1


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "huella-motor":
        print(huella_motor())
        return 0
    from fha import estado, seguridad

    if cmd == "comprobar":
        seguridad.comprobar_entorno()
        print("Configuración correcta: FOOTBALL HISTORY AI")
        return 0
    if cmd == "descifrar":
        seguridad.comprobar_entorno()
        print("Estado recuperado" if estado.descifrar() else "Sin estado previo: primera ejecución")
        return 0
    if cmd == "guiones":
        seguridad.comprobar_entorno()
        return cmd_guiones(int(argv[1]) if len(argv) > 1 else 5)
    if cmd == "cifrar":
        print("Estado guardado cifrado" if estado.cifrar() else "No hay estado que guardar")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
