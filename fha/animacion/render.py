"""Convierte escenas HTML en clips MP4 (1080x1920, 30 fps) con Chromium sin pantalla.

Cada fotograma se calcula fijando el reloj de las animaciones CSS en un instante exacto, así el
resultado es idéntico en cada ejecución y no depende de la velocidad de la máquina.
"""
from __future__ import annotations

import base64
import subprocess
from pathlib import Path

from fha.animacion import plantillas

FPS = 30


def fuentes(dir_fuentes: Path) -> dict[str, str]:
    out = {}
    for clave, patron in (("bebas", "BebasNeue*.ttf"), ("oswald", "Oswald*.ttf")):
        f = next(iter(sorted(dir_fuentes.glob(patron))), None)
        if f:
            # incrustadas: una página cargada con set_content no puede leer file://
            out[clave] = "data:font/ttf;base64," + base64.b64encode(f.read_bytes()).decode()
    return out


class Renderizador:
    def __init__(self, dir_fuentes: Path):
        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._nav = self._pw.chromium.launch(args=["--disable-gpu", "--font-render-hinting=none"])
        self._pag = None
        self._fuentes = fuentes(dir_fuentes)

    def cerrar(self) -> None:
        try:
            self._nav.close()
        finally:
            self._pw.stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cerrar()

    def _cargar(self, spec: dict, duracion: float) -> None:
        # una página nueva por escena: reutilizarla deja restos de la escena anterior en algunos fotogramas
        if self._pag is not None:
            self._pag.close()
        self._pag = self._nav.new_page(viewport={"width": plantillas.W, "height": plantillas.H})
        self._pag.set_content(plantillas.pagina(spec, duracion, self._fuentes), wait_until="load")
        self._pag.evaluate("document.fonts.ready")

    def clip(self, spec: dict, duracion: float, destino: Path, fotograma_clave: Path | None = None) -> Path:
        self._cargar(spec, duracion)
        n = max(1, round(duracion * FPS))
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg",
               "-i", "-", "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
               "-pix_fmt", "yuv420p", "-r", str(FPS), str(destino)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        clave_en = min(n - 1, int(n * 0.7))
        try:
            for i in range(n):
                self._pag.evaluate(f"fijarTiempo({i * 1000 / FPS:.3f})")
                img = self._pag.screenshot(type="jpeg", quality=93)
                proc.stdin.write(img)
                if fotograma_clave is not None and i == clave_en:
                    fotograma_clave.write_bytes(img)
        finally:
            proc.stdin.close()
            rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg no pudo crear {destino.name}")
        return destino

    def imagen(self, spec: dict, duracion: float, segundo: float, destino: Path) -> Path:
        self._cargar(spec, duracion)
        self._pag.evaluate(f"fijarTiempo({segundo * 1000:.0f})")
        destino.write_bytes(self._pag.screenshot(type="jpeg", quality=93))
        return destino
