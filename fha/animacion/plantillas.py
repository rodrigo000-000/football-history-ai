"""Escenas animadas de FOOTBALL HISTORY AI, dibujadas por código (HTML + SVG + CSS).

Cada escena acompaña a una frase de la narración. Es ilustración plana, nunca foto ni vídeo real:
no puede confundirse con imágenes auténticas de los hechos. Las personas son monigotes genéricos
(misma cara para todos) y los escudos son genéricos (colores + siglas), nunca los oficiales.

Zona útil: y = 120…1130. Debajo van los subtítulos (hasta y≈1360) y la interfaz de YouTube.
"""
from __future__ import annotations

import html
import math
import json
import re

W, H = 1080, 1920

VERDE = "#2ECC71"
VERDE_OSCURO = "#0B3D1F"
DORADO = "#D4AF37"
BLANCO = "#FFFFFF"

PLANTILLAS = {
    "titular": "Frase de impacto: titulo (1-4 palabras) grande + icono. Ideal para el gancho y el desenlace.",
    "versus": "Dos equipos frente a frente: equipo_a/siglas_a/colores_a contra equipo_b/siglas_b/colores_b; "
              "subtitulo = competición o ronda.",
    "marcador": "Marcador de estadio: siglas_a, siglas_b, goles_a, goles_b (los números suben al ritmo de la voz); "
                "minuto opcional; subtitulo opcional.",
    "cifra": "Un número enorme que sube contando: cifra (solo dígitos, puntos o comas) + unidad (p. ej. 'GOLES', "
             "'ESPECTADORES', 'AÑOS'); subtitulo opcional.",
    "fecha_lugar": "Hoja de calendario + chincheta de lugar: fecha (p. ej. '11 ABRIL 2001') y lugar "
                   "(estadio o ciudad).",
    "pizarra": "Pizarra táctica con dos equipos y una flecha de jugada: titulo (2-3 palabras, p. ej. "
               "'CONTRAATAQUE', 'PRESIÓN ALTA'); colores_a/colores_b.",
    "jugador": "Monigote genérico de futbolista con la camiseta (colores_a) y un rótulo con su nombre: titulo = "
               "nombre; dorsal opcional; bocadillo opcional (exclamación de 1-3 palabras, nunca una cita inventada).",
    "lista": "2-3 datos cortos que aparecen uno a uno: titulo + items (máx. 28 caracteres cada uno).",
    "trofeo": "Copa dorada con destellos y confeti: titulo (el título o logro).",
    "cronometro": "Reloj de partido que corre hasta el minuto clave: minuto (p. ej. '90+3') + titulo.",
    "estadio": "Grada llena de noche con flashes y focos: titulo (ambiente, afición, estadio).",
}

ICONOS = ["balon", "trofeo", "silbato", "reloj", "estrella", "porteria", "ninguno"]
SFX = ["", "whoosh", "impact", "crowd_roar", "whistle", "heartbeat_low"]

_HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _e(s: str) -> str:
    return html.escape(str(s or ""), quote=True)


def color(valor: str, defecto: str) -> str:
    return valor if isinstance(valor, str) and _HEX.match(valor.strip()) else defecto


def siglas(nombre: str, dadas: str = "") -> str:
    s = re.sub(r"[^A-ZÁÉÍÓÚÑÜ0-9]", "", (dadas or "").upper())[:4]
    if len(s) >= 2:
        return s
    letras = re.sub(r"[^A-Za-zÁÉÍÓÚÑÜáéíóúñü ]", "", nombre or "").strip()
    return (letras[:3] or "EQ").upper()


def tam_texto(texto: str, base: int, ancho: int = 940, factor: float = 0.42) -> int:
    """Tamaño de letra (Bebas Neue) para que el texto quepa en `ancho` px en una línea, o en dos si es largo."""
    texto = (texto or "").strip()
    palabras = texto.split() or [""]
    if len(texto) > 11 and len(palabras) > 1:
        n = max(max(len(p) for p in palabras), math.ceil(len(texto) / 2) + 1)
    else:
        n = max(len(texto), 1)
    return int(max(min(base, ancho / (n * factor)), 54))

def svg_icono(nombre: str, tam: int = 360) -> str:
    g = {
        "balon": f"""<circle cx="50" cy="50" r="46" fill="#fff" stroke="#111" stroke-width="4"/>
            <polygon points="50,30 66,42 60,61 40,61 34,42" fill="#111"/>
            <path d="M50 30 L50 6 M66 42 L88 34 M60 61 L74 82 M40 61 L26 82 M34 42 L12 34" stroke="#111" stroke-width="4"/>
            <path d="M38 8 L50 6 L62 8 M86 26 L88 34 L92 48 M80 78 L74 82 L62 92 M38 92 L26 82 L18 76 M8 48 L12 34 L16 24" stroke="#111" stroke-width="4" fill="none"/>""",
        "trofeo": f"""<path d="M28 10 H72 V40 C72 58 62 66 50 66 C38 66 28 58 28 40 Z" fill="{DORADO}" stroke="#7a5c10" stroke-width="3"/>
            <path d="M28 18 H14 C14 36 22 42 30 44 M72 18 H86 C86 36 78 42 70 44" fill="none" stroke="{DORADO}" stroke-width="6"/>
            <rect x="44" y="64" width="12" height="14" fill="{DORADO}"/><rect x="32" y="78" width="36" height="12" rx="3" fill="#7a5c10"/>
            <path d="M38 16 L40 42" stroke="#fff6c8" stroke-width="5" stroke-linecap="round" opacity=".8"/>""",
        "silbato": f"""<path d="M12 46 C12 32 24 24 36 24 H86 V40 H66 C70 46 70 54 68 58 C64 72 50 78 38 76 C22 74 12 62 12 46 Z" fill="#cfd8dc" stroke="#37474f" stroke-width="4"/>
            <circle cx="38" cy="50" r="10" fill="#37474f"/><rect x="70" y="16" width="14" height="10" fill="#37474f"/>""",
        "reloj": f"""<circle cx="50" cy="54" r="40" fill="#fff" stroke="#111" stroke-width="6"/>
            <rect x="42" y="4" width="16" height="10" rx="3" fill="#111"/>
            <path d="M50 54 L50 26" stroke="{VERDE_OSCURO}" stroke-width="6" stroke-linecap="round" class="aguja"/>
            <circle cx="50" cy="54" r="5" fill="#111"/>""",
        "estrella": f"""<polygon points="50,4 62,36 96,38 69,58 79,92 50,72 21,92 31,58 4,38 38,36" fill="{DORADO}" stroke="#7a5c10" stroke-width="3"/>""",
        "porteria": f"""<rect x="8" y="22" width="84" height="56" fill="none" stroke="#fff" stroke-width="6"/>
            <path d="M8 22 L20 34 H80 L92 22 M20 34 V78 M80 34 V78" stroke="#fff" stroke-width="3" fill="none"/>
            <path d="M24 40 H76 M24 50 H76 M24 60 H76 M24 70 H76 M32 34 V78 M44 34 V78 M56 34 V78 M68 34 V78" stroke="#ffffff88" stroke-width="2"/>
            <circle cx="62" cy="60" r="9" fill="#fff" stroke="#111" stroke-width="3"/>""",
    }.get(nombre)
    if not g:
        return ""
    return f'<svg width="{tam}" height="{tam}" viewBox="0 0 100 100">{g}</svg>'


def svg_escudo(c1: str, c2: str, sig: str, tam: int = 330) -> str:
    fs = 34 if len(sig) <= 3 else 27
    return f"""<svg width="{tam}" height="{int(tam * 1.15)}" viewBox="0 0 100 115">
      <path d="M50 3 L94 16 V56 C94 84 74 102 50 112 C26 102 6 84 6 56 V16 Z" fill="{c1}" stroke="#111" stroke-width="4"/>
      <path d="M50 3 L94 16 V40 H6 V16 Z" fill="{c2}" opacity=".95"/>
      <path d="M6 40 H94" stroke="#111" stroke-width="3"/>
      <rect x="18" y="52" width="64" height="34" rx="6" fill="#00000055"/>
      <text x="50" y="80" text-anchor="middle" font-family="Bebas" font-size="{fs}" fill="#fff" letter-spacing="1">{_e(sig)}</text>
      <path d="M50 12 L54 22 L65 22 L56 28 L60 38 L50 32 L40 38 L44 28 L35 22 L46 22 Z" fill="{DORADO}" stroke="#111" stroke-width="1.5"/>
    </svg>"""


def svg_jugador(c1: str, c2: str, dorsal: str, tam: int = 560) -> str:
    d = _e(dorsal)[:2]
    return f"""<svg width="{tam}" height="{int(tam * 1.5)}" viewBox="0 0 200 300">
      <ellipse cx="100" cy="292" rx="62" ry="8" fill="#00000044"/>
      <rect x="72" y="214" width="20" height="62" rx="8" fill="#f1c9a5"/><rect x="108" y="214" width="20" height="62" rx="8" fill="#f1c9a5"/>
      <rect x="70" y="244" width="24" height="30" rx="6" fill="{c2}"/><rect x="106" y="244" width="24" height="30" rx="6" fill="{c2}"/>
      <path d="M64 274 H96 V286 H58 C58 280 60 274 64 274 Z M104 274 H136 C140 274 142 280 142 286 H104 Z" fill="#111"/>
      <path d="M66 196 H134 L138 236 H62 Z" fill="#fff" stroke="#111" stroke-width="3"/>
      <path d="M62 104 C74 96 86 94 100 94 C114 94 126 96 138 104 L166 160 L146 172 L134 150 L134 204 H66 L66 150 L54 172 L34 160 Z" fill="{c1}" stroke="#111" stroke-width="4" stroke-linejoin="round"/>
      <path d="M34 160 L54 172 L46 186 L28 176 Z M166 160 L146 172 L154 186 L172 176 Z" fill="#f1c9a5" stroke="#111" stroke-width="3"/>
      <path d="M86 96 L100 112 L114 96" fill="none" stroke="{c2}" stroke-width="6"/>
      <text x="100" y="178" text-anchor="middle" font-family="Bebas" font-size="58" fill="{c2}" stroke="#111" stroke-width="1.5">{d}</text>
      <circle cx="100" cy="58" r="40" fill="#f1c9a5" stroke="#111" stroke-width="4"/>
      <path d="M60 52 C58 24 80 12 100 14 C124 14 144 28 140 54 C132 40 118 34 100 36 C84 36 70 42 60 52 Z" fill="#3b2a20" stroke="#111" stroke-width="3"/>
      <circle cx="86" cy="62" r="5" fill="#111"/><circle cx="114" cy="62" r="5" fill="#111"/>
      <path d="M86 78 C94 86 106 86 114 78" fill="none" stroke="#111" stroke-width="4" stroke-linecap="round"/>
      <circle cx="78" cy="74" r="5" fill="#f3a3a3" opacity=".6"/><circle cx="122" cy="74" r="5" fill="#f3a3a3" opacity=".6"/>
    </svg>"""


# --------------------------------------------------------------------------- fondos

def fondo(tipo: str, c1: str = VERDE, c2: str = DORADO) -> str:
    if tipo == "rayos_verde":
        return (f'<div class="fondo" style="background:radial-gradient(circle at 50% 36%,#1f8a4c,#06301a 75%)"></div>'
                f'<div class="rayos" style="background:repeating-conic-gradient(from 0deg at 50% 50%,#ffffff12 0 7.5deg,transparent 7.5deg 15deg)"></div>'
                '<div class="vineta"></div>')
    if tipo == "rayos_oscuro":
        return ('<div class="fondo" style="background:radial-gradient(circle at 50% 36%,#3a2d0c,#0c0c0c 75%)"></div>'
                f'<div class="rayos" style="background:repeating-conic-gradient(from 0deg at 50% 50%,{DORADO}1c 0 7.5deg,transparent 7.5deg 15deg)"></div>'
                '<div class="vineta"></div>')
    if tipo == "estadio":
        gente = "".join(
            f'<i style="left:{(k * 37) % 1080}px;top:{20 + (k * 53) % 290}px;background:{["#f5f5f5", c1, c2, "#e74c3c", "#3498db", "#f1c40f"][k % 6]}"></i>'
            for k in range(170))
        return f"""<div class="fondo" style="background:linear-gradient(#050b1f 0,#0d1b3d 380px,#15264f 420px)"></div>
          <div class="foco" style="left:120px"></div><div class="foco" style="left:860px"></div>
          <div class="grada">{gente}</div>
          <div class="cesped"></div><div class="vineta"></div>"""
    if tipo == "cesped":
        return """<div class="fondo" style="background:repeating-linear-gradient(0deg,#1e8b47 0 160px,#23a052 160px 320px)"></div>
          <div class="lineas"><div class="circulo"></div><div class="medio"></div></div><div class="vineta"></div>"""
    if tipo == "madera":
        return """<div class="fondo" style="background:repeating-linear-gradient(115deg,#5a3a1e 0 26px,#4d3118 26px 52px)"></div>
          <div class="vineta"></div>"""
    if tipo == "dividido":
        return f"""<div class="fondo" style="background:{c1}"></div>
          <div class="fondo mitad" style="background:{c2}"></div>
          <div class="fondo" style="background:radial-gradient(circle at 50% 40%,transparent 30%,#00000088 90%)"></div>
          <div class="raya"></div>"""
    return '<div class="fondo" style="background:#0B3D1F"></div>'


CSS = """
@font-face{font-family:Bebas;src:url('@@BEBAS@@')}
@font-face{font-family:Oswald;src:url('@@OSWALD@@');font-weight:200 700}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:1080px;height:1920px;overflow:hidden;background:#000}
.lienzo{position:absolute;inset:0;overflow:hidden;font-family:Oswald,sans-serif;color:#fff}
.fondo{position:absolute;inset:0}
.mitad{clip-path:polygon(62% 0,100% 0,100% 100%,38% 100%)}
.raya{position:absolute;left:50%;top:-200px;width:14px;height:2400px;background:@@DORADO@@;transform:translateX(-50%) rotate(11deg);box-shadow:0 0 30px #000a}
.rayos{position:absolute;left:-900px;top:-1240px;width:2880px;height:2880px;animation:girar 40s linear both}
.vineta{position:absolute;inset:0;background:radial-gradient(circle at 50% 40%,transparent 45%,#000000a8 100%)}
.foco{position:absolute;top:60px;width:100px;height:40px;border-radius:20px;background:#fffbe6;box-shadow:0 0 90px 60px #fff6c066;animation:parpadeo 2.2s ease-in-out infinite both}
.grada{position:absolute;left:0;right:0;top:400px;height:330px;background:linear-gradient(#1b2c57,#0e1935)}
.grada i{position:absolute;width:20px;height:20px;border-radius:50%;animation:saltar .7s ease-in-out infinite alternate both}
.grada i:nth-child(3n){animation-delay:-.25s}.grada i:nth-child(3n+1){animation-delay:-.5s}
.cesped{position:absolute;left:0;right:0;top:730px;bottom:0;background:repeating-linear-gradient(0deg,#1e8b47 0 120px,#23a052 120px 240px)}
.lineas{position:absolute;inset:0}
.lineas .medio{position:absolute;left:0;right:0;top:640px;height:8px;background:#ffffffaa}
.lineas .circulo{position:absolute;left:290px;top:394px;width:500px;height:500px;border:8px solid #ffffffaa;border-radius:50%}
.centro{position:absolute;left:0;right:0;top:170px;height:1000px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
.titulo{font-family:Bebas;color:#fff;line-height:.95;letter-spacing:2px;text-shadow:0 8px 0 #0008,0 0 40px #0009;-webkit-text-stroke:3px #111;padding:0 50px}
.etiqueta{font-family:Bebas;font-size:66px;color:#111;background:@@DORADO@@;padding:6px 30px 0;border-radius:12px;letter-spacing:3px;box-shadow:0 8px 0 #0006}
.sub{font-family:Oswald;font-weight:700;font-size:54px;color:@@DORADO@@;text-shadow:0 5px 0 #000a;padding:0 60px;text-transform:uppercase}
.caja{background:#0d1117ee;border:6px solid #fff;border-radius:34px;box-shadow:0 18px 0 #0008}
.pop{animation:pop .55s cubic-bezier(.2,1.6,.4,1) both}
.entra-izq{animation:izq .6s cubic-bezier(.2,1.2,.4,1) both}
.entra-der{animation:der .6s cubic-bezier(.2,1.2,.4,1) both}
.cae{animation:cae .5s cubic-bezier(.3,1.5,.5,1) both}
.sube{animation:sube .5s ease-out both}
.late{animation:late 1.1s ease-in-out infinite alternate both}
.flota{animation:flota 2.4s ease-in-out infinite alternate both}
.brillo{animation:brillo 1.4s ease-in-out infinite alternate both}
@keyframes girar{to{transform:rotate(60deg)}}
@keyframes parpadeo{50%{opacity:.75}}
@keyframes saltar{to{transform:translateY(-10px)}}
@keyframes pop{0%{transform:scale(0);opacity:0}100%{transform:scale(1);opacity:1}}
@keyframes izq{0%{transform:translateX(-900px)}100%{transform:none}}
@keyframes der{0%{transform:translateX(900px)}100%{transform:none}}
@keyframes cae{0%{transform:translateY(-700px) rotate(-8deg);opacity:0}100%{transform:none;opacity:1}}
@keyframes sube{0%{transform:translateY(60px);opacity:0}100%{transform:none;opacity:1}}
@keyframes late{to{transform:scale(1.05)}}
@keyframes flota{to{transform:translateY(-18px)}}
@keyframes brillo{to{filter:brightness(1.25) drop-shadow(0 0 30px #ffd86b)}}
@keyframes dibuja{to{stroke-dashoffset:0}}
@keyframes rueda{to{transform:rotate(330deg)}}
@keyframes confeti{0%{transform:translateY(-200px) rotate(0)}100%{transform:translateY(1500px) rotate(720deg)}}
@keyframes flash{0%,100%{opacity:0}50%{opacity:1}}
"""


def _d(seg: float) -> str:
    return f"animation-delay:{seg:.2f}s"


# --------------------------------------------------------------------------- plantillas

def _titular(d: dict, dur: float) -> tuple[str, str]:
    t = d.get("titulo", "")
    fs = tam_texto(t, 260)
    ic = svg_icono(d.get("icono", "balon"), 460)
    sub = f'<div class="sub sube" style="margin-top:40px;{_d(0.5)}">{_e(d.get("subtitulo"))}</div>' if d.get("subtitulo") else ""
    cuerpo = f"""<div class="centro">
        {f'<div class="pop flota" style="{_d(0.05)}">{ic}</div>' if ic else '<div style="height:260px"></div>'}
        <div class="titulo cae" style="font-size:{fs}px;margin-top:40px;{_d(0.2)}">{_e(t)}</div>{sub}</div>"""
    return fondo("rayos_verde" if d.get("_n", 0) % 2 == 0 else "rayos_oscuro"), cuerpo


def _colores(d: dict, clave: str, def1: str, def2: str) -> tuple[str, str]:
    cs = d.get(clave) or []
    return color(cs[0] if cs else "", def1), color(cs[1] if len(cs) > 1 else "", def2)


def _versus(d: dict, dur: float) -> tuple[str, str]:
    ca1, ca2 = _colores(d, "colores_a", "#C0392B", "#FFFFFF")
    cb1, cb2 = _colores(d, "colores_b", "#1F5FA8", "#FFFFFF")
    sa, sb = siglas(d.get("equipo_a"), d.get("siglas_a")), siglas(d.get("equipo_b"), d.get("siglas_b"))
    na, nb = d.get("equipo_a", ""), d.get("equipo_b", "")
    sub = (f'<div class="etiqueta pop" style="position:absolute;top:150px;left:0;right:0;margin:0 auto;width:max-content;'
           f'max-width:960px;font-size:{tam_texto(d.get("subtitulo", ""), 66, 900, 0.42)}px;{_d(0.9)}">{_e(d.get("subtitulo"))}</div>'
           if d.get("subtitulo") else "")
    cuerpo = f"""{sub}
      <div style="position:absolute;left:30px;top:280px;width:520px;text-align:center" class="entra-izq">
        {svg_escudo(ca1, ca2, sa, 360)}<div class="titulo" style="font-size:{tam_texto(na, 96, 500)}px;margin-top:6px;padding:0">{_e(na)}</div></div>
      <div style="position:absolute;right:30px;top:640px;width:520px;text-align:center;{_d(0.2)}" class="entra-der">
        {svg_escudo(cb1, cb2, sb, 360)}<div class="titulo" style="font-size:{tam_texto(nb, 96, 500)}px;margin-top:6px;padding:0">{_e(nb)}</div></div>
      <div class="titulo pop late" style="position:absolute;left:0;right:0;top:600px;text-align:center;font-size:210px;color:{DORADO};{_d(0.45)}">VS</div>"""
    return fondo("dividido", ca1, cb1), cuerpo


def _marcador(d: dict, dur: float) -> tuple[str, str]:
    sa, sb = siglas(d.get("equipo_a"), d.get("siglas_a")), siglas(d.get("equipo_b"), d.get("siglas_b"))
    ca = color((d.get("colores_a") or [""])[0], "#C0392B")
    cb = color((d.get("colores_b") or [""])[0], "#1F5FA8")
    ga, gb = d.get("goles_a", "0"), d.get("goles_b", "0")
    t0, t1 = 0.35, max(0.9, min(dur * 0.55, dur - 0.8))
    minuto = f'<div class="etiqueta pop" style="margin-top:36px;{_d(0.6)}">MIN {_e(d.get("minuto"))}\'</div>' if d.get("minuto") else ""
    sub = f'<div class="sub sube" style="margin-bottom:40px">{_e(d.get("subtitulo"))}</div>' if d.get("subtitulo") else ""
    cuerpo = f"""<div class="centro">{sub}
      <div class="caja pop" style="display:flex;align-items:center;gap:18px;padding:40px 30px">
        <div style="text-align:center"><div style="width:150px;height:22px;background:{ca};border-radius:8px"></div>
          <div class="titulo" style="font-size:100px;padding:0;-webkit-text-stroke:0">{_e(sa)}</div></div>
        <div style="display:flex;gap:14px">
          <div class="titulo" style="font-size:250px;padding:0 10px;color:{DORADO};-webkit-text-stroke:0;min-width:150px" data-cuenta="{_e(ga)}" data-t0="{t0}" data-t1="{t1}">0</div>
          <div class="titulo" style="font-size:200px;padding:0;-webkit-text-stroke:0">-</div>
          <div class="titulo" style="font-size:250px;padding:0 10px;color:{DORADO};-webkit-text-stroke:0;min-width:150px" data-cuenta="{_e(gb)}" data-t0="{t0}" data-t1="{t1}">0</div></div>
        <div style="text-align:center"><div style="width:150px;height:22px;background:{cb};border-radius:8px"></div>
          <div class="titulo" style="font-size:100px;padding:0;-webkit-text-stroke:0">{_e(sb)}</div></div>
      </div>{minuto}</div>"""
    return fondo("estadio", ca, cb), cuerpo


def _cifra(d: dict, dur: float) -> tuple[str, str]:
    c = d.get("cifra", "")
    t1 = max(0.9, min(dur * 0.6, dur - 0.7))
    fs = tam_texto(c, 520, 980, 0.5)
    sub = f'<div class="sub sube" style="margin-top:30px;{_d(t1)}">{_e(d.get("subtitulo"))}</div>' if d.get("subtitulo") else ""
    cuerpo = f"""<div class="centro">
      <div class="titulo pop brillo" style="font-size:{fs}px;color:{DORADO};{_d(0.05)}" data-cuenta="{_e(c)}" data-t0="0.15" data-t1="{t1}">0</div>
      <div class="etiqueta sube" style="font-size:120px;margin-top:20px;{_d(0.3)}">{_e(d.get("unidad"))}</div>{sub}</div>"""
    return fondo("rayos_oscuro"), cuerpo


def _fecha_lugar(d: dict, dur: float) -> tuple[str, str]:
    partes = (d.get("fecha") or "").upper().split()
    dia = next((p for p in partes if p.isdigit() and len(p) <= 2), "")
    anio = next((p for p in partes if p.isdigit() and len(p) == 4), "")
    mes = " ".join(p for p in partes if p not in (dia, anio) and p != "DE")
    lugar = d.get("lugar", "")
    pin = f"""<svg width="120" height="150" viewBox="0 0 40 50"><path d="M20 48 C8 32 4 24 4 17 A16 16 0 0 1 36 17 C36 24 32 32 20 48 Z" fill="#e74c3c" stroke="#111" stroke-width="2.5"/><circle cx="20" cy="17" r="6" fill="#fff"/></svg>"""
    cuerpo = f"""<div class="centro">
      <div class="caja cae" style="width:720px;background:#fff;border-color:#111;overflow:hidden;color:#111">
        <div style="background:#e74c3c;height:120px;border-bottom:6px solid #111;font-family:Bebas;font-size:96px;color:#fff;padding-top:12px">{_e(mes or "")}</div>
        <div style="font-family:Bebas;font-size:{300 if dia else 230}px;line-height:1.05;padding-top:20px">{_e(dia or anio)}</div>
        {f'<div style="font-family:Bebas;font-size:110px;padding-bottom:20px;color:{VERDE_OSCURO}">{_e(anio)}</div>' if dia and anio else ''}
      </div>
      {f'<div style="display:flex;align-items:center;gap:16px;margin-top:40px" class="sube" ><div class="cae" style="{_d(0.55)}">{pin}</div><div class="titulo" style="font-size:{tam_texto(lugar, 130, 800)}px;padding:0">{_e(lugar)}</div></div>' if lugar else ''}
    </div>"""
    return fondo("cesped"), cuerpo.replace('class="sube" >', f'class="sube" style="{_d(0.45)}">')


def _pizarra(d: dict, dur: float) -> tuple[str, str]:
    ca = color((d.get("colores_a") or [""])[0], "#e74c3c")
    cb = color((d.get("colores_b") or [""])[0], "#f1c40f")
    a = [(50, 150), (20, 120), (40, 120), (60, 120), (80, 120), (25, 95), (50, 100), (75, 95), (30, 75), (70, 75), (50, 70)]
    b = [(50, 10), (20, 35), (40, 38), (60, 38), (80, 35), (30, 55), (50, 52), (70, 55), (25, 68), (75, 68), (50, 62)]
    pts = "".join(f'<circle cx="{x}" cy="{y}" r="4" fill="{ca}" stroke="#111" stroke-width="1.2"/>' for x, y in a)
    pts += "".join(f'<circle cx="{x}" cy="{y}" r="4" fill="{cb}" stroke="#111" stroke-width="1.2"/>' for x, y in b)
    t1 = max(0.8, dur * 0.35)
    cuerpo = f"""<div class="centro">
      <div class="etiqueta pop" style="font-size:84px;{_d(0.05)}">{_e(d.get("titulo"))}</div>
      <div class="sube" style="margin-top:40px;{_d(0.15)}"><svg width="700" height="875" viewBox="0 0 100 160" style="border-radius:24px;box-shadow:0 18px 0 #0008">
        <rect width="100" height="160" fill="#1f8a4c"/>
        <g fill="none" stroke="#ffffffcc" stroke-width="1"><rect x="4" y="4" width="92" height="152"/><path d="M4 80 H96"/><circle cx="50" cy="80" r="12"/>
        <rect x="28" y="4" width="44" height="18"/><rect x="28" y="138" width="44" height="18"/></g>
        {pts}
        <path d="M70 75 C 82 60 80 40 62 26" fill="none" stroke="{DORADO}" stroke-width="2.6" stroke-linecap="round" stroke-dasharray="80" stroke-dashoffset="80" style="animation:dibuja .9s ease-out both;{_d(t1)}"/>
        <path d="M30 75 C 24 60 30 50 40 44" fill="none" stroke="#fff" stroke-width="2" stroke-dasharray="3 3" style="animation:sube .4s both;{_d(t1 + 0.3)}"/>
      </svg></div></div>"""
    return fondo("madera"), cuerpo


def _jugador(d: dict, dur: float) -> tuple[str, str]:
    c1, c2 = _colores(d, "colores_a", "#C0392B", "#FFFFFF")
    nombre = d.get("titulo", "")
    bocadillo = d.get("bocadillo", "")
    globo = f"""<div class="pop" style="position:absolute;right:60px;top:200px;{_d(max(0.7, dur * 0.4))}">
        <div style="background:#fff;color:#111;font-family:Bebas;font-size:96px;padding:18px 40px 6px;border-radius:34px;border:6px solid #111;box-shadow:0 10px 0 #0007">{_e(bocadillo)}</div>
        <div style="position:absolute;left:70px;bottom:-38px;width:0;height:0;border-left:24px solid transparent;border-right:24px solid transparent;border-top:40px solid #111"></div></div>""" if bocadillo else ""
    cuerpo = f"""<div class="centro"><div class="cae" style="{_d(0.05)}"><div class="flota">{svg_jugador(c1, c2, d.get("dorsal", ""), 560)}</div></div>
      <div class="etiqueta entra-izq" style="font-size:{tam_texto(nombre, 110, 940, 0.42)}px;margin-top:10px;{_d(0.3)}">{_e(nombre)}</div></div>{globo}"""
    return fondo("rayos_verde"), cuerpo


def _lista(d: dict, dur: float) -> tuple[str, str]:
    items = [i for i in (d.get("items") or []) if i][:3]
    paso = max(0.45, (dur * 0.7) / max(len(items), 1))
    filas = "".join(
        f"""<div class="entra-izq" style="display:flex;align-items:center;gap:26px;margin-top:44px;width:960px;{_d(0.3 + k * paso)}">
          <div style="flex:none;width:140px;height:140px;border-radius:50%;background:{DORADO};color:#111;font-family:Bebas;font-size:110px;line-height:150px;text-align:center;box-shadow:0 8px 0 #0007">{k + 1}</div>
          <div class="caja" style="flex:1;padding:24px 34px;text-align:left;font-family:Oswald;font-weight:700;font-size:{66 if len(it) < 20 else 54}px;line-height:1.1;text-transform:uppercase">{_e(it)}</div></div>"""
        for k, it in enumerate(items))
    cuerpo = f"""<div class="centro"><div class="titulo pop" style="font-size:{tam_texto(d.get('titulo', ''), 170)}px">{_e(d.get("titulo"))}</div>{filas}</div>"""
    return fondo("rayos_verde"), cuerpo


def _trofeo(d: dict, dur: float) -> tuple[str, str]:
    conf = "".join(
        f'<i style="position:absolute;left:{(k * 89) % 1080}px;top:-60px;width:22px;height:38px;background:{[DORADO, VERDE, "#fff", "#e74c3c"][k % 4]};'
        f'animation:confeti {2.2 + (k % 5) * 0.4:.1f}s linear infinite both;animation-delay:{-(k * 0.37) % 3:.2f}s"></i>'
        for k in range(40))
    t = d.get("titulo", "")
    cuerpo = f"""<div style="position:absolute;inset:0">{conf}</div>
      <div class="centro"><div class="pop brillo" style="{_d(0.05)}">{svg_icono("trofeo", 680)}</div>
      <div class="titulo cae" style="font-size:{tam_texto(t, 170)}px;margin-top:10px;{_d(0.35)}">{_e(t)}</div></div>"""
    return fondo("rayos_oscuro"), cuerpo


def _cronometro(d: dict, dur: float) -> tuple[str, str]:
    m = d.get("minuto", "")
    t1 = max(0.9, min(dur * 0.6, dur - 0.7))
    cuerpo = f"""<div class="centro">
      <div class="pop" style="position:relative;width:560px;height:560px;{_d(0.05)}">
        <svg width="560" height="560" viewBox="0 0 100 100" style="position:absolute;left:0;top:0">
          <circle cx="50" cy="50" r="46" fill="#fff" stroke="#111" stroke-width="5"/>
          <g stroke="#111" stroke-width="2.5">{''.join(f'<line x1="50" y1="9" x2="50" y2="15" transform="rotate({k * 30} 50 50)"/>' for k in range(12))}</g></svg>
        <div style="position:absolute;left:265px;top:70px;width:30px;height:210px;border-radius:15px;background:{VERDE_OSCURO};transform-origin:50% 100%;animation:rueda {t1:.2f}s cubic-bezier(.2,.7,.3,1) both"></div>
        <div style="position:absolute;left:252px;top:252px;width:56px;height:56px;border-radius:50%;background:#111"></div>
      </div>
      <div class="caja pop" style="margin-top:40px;padding:10px 50px 0;{_d(0.2)}"><span class="titulo" style="font-size:240px;color:{DORADO};-webkit-text-stroke:0;padding:0" data-cuenta="{_e(m)}" data-t0="0.2" data-t1="{t1}">0</span><span class="titulo" style="font-size:240px;-webkit-text-stroke:0;padding:0">'</span></div>
      <div class="titulo cae" style="font-size:{tam_texto(d.get('titulo', ''), 150)}px;margin-top:40px;{_d(t1)}">{_e(d.get("titulo"))}</div></div>"""
    return fondo("rayos_verde"), cuerpo

def _estadio(d: dict, dur: float) -> tuple[str, str]:
    flashes = "".join(
        f'<i style="position:absolute;left:{(k * 131) % 1040}px;top:{430 + (k * 71) % 290}px;width:26px;height:26px;border-radius:50%;'
        f'background:#fff;box-shadow:0 0 40px 20px #fff;animation:flash .25s both;animation-delay:{0.3 + (k * 0.29) % max(dur - 0.4, 0.5):.2f}s"></i>'
        for k in range(14))
    t = d.get("titulo", "")
    cuerpo = f"""<div style="position:absolute;inset:0">{flashes}</div>
      <div class="titulo cae" style="position:absolute;left:0;right:0;top:860px;text-align:center;font-size:{tam_texto(t, 190)}px;{_d(0.2)}">{_e(t)}</div>"""
    return fondo("estadio"), cuerpo


CONSTRUCTORES = {
    "titular": _titular, "versus": _versus, "marcador": _marcador, "cifra": _cifra, "fecha_lugar": _fecha_lugar,
    "pizarra": _pizarra, "jugador": _jugador, "lista": _lista, "trofeo": _trofeo, "cronometro": _cronometro,
    "estadio": _estadio,
}

JS = r"""
function cuentaTexto(fin, p){
  // anima la primera cifra del texto ("90+3" -> 90; "100.000" -> 100000) y termina en el texto exacto
  const m = fin.match(/\d[\d.,]*/); if(!m) return fin;
  if(p >= 1) return fin;
  const limpio = m[0].replace(/[.,](?=\d{3}(\D|$))/g, '');
  const n = parseInt(limpio, 10); if(isNaN(n)) return fin;
  const v = Math.round(n * p);
  let s = String(v);
  if(/[.,]\d{3}/.test(m[0])) s = v.toLocaleString('es-ES');
  return fin.slice(0, m.index) + s;
}
window.fijarTiempo = function(ms){
  document.getAnimations().forEach(a => { a.pause(); a.currentTime = ms; });
  const t = ms / 1000;
  document.querySelectorAll('[data-cuenta]').forEach(el => {
    const t0 = parseFloat(el.dataset.t0), t1 = parseFloat(el.dataset.t1);
    let p = Math.min(Math.max((t - t0) / Math.max(t1 - t0, 0.01), 0), 1);
    p = 1 - Math.pow(1 - p, 3);
    el.textContent = cuentaTexto(el.dataset.cuenta, p);
  });
};
"""


def pagina(spec: dict, duracion: float, fuentes: dict[str, str]) -> str:
    """HTML completo de una escena. `fuentes` = {'bebas': ruta, 'oswald': ruta} (file://)."""
    tipo = spec.get("plantilla") if spec.get("plantilla") in CONSTRUCTORES else "titular"
    f, cuerpo = CONSTRUCTORES[tipo](spec, duracion)
    css = (CSS.replace("@@BEBAS@@", fuentes.get("bebas", "")).replace("@@OSWALD@@", fuentes.get("oswald", ""))
           .replace("@@DORADO@@", DORADO))
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{css}</style></head><body>"
            f"<div class='lienzo'>{f}{cuerpo}</div><script>{JS}</script></body></html>")


def describir_para_ia() -> str:
    return "\n".join(f"- {k}: {v}" for k, v in PLANTILLAS.items())


def resumen(spec: dict) -> str:
    return json.dumps(spec, ensure_ascii=False)
