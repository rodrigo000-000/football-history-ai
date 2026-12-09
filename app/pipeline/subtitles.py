"""Subtítulos ASS estilo Shorts a partir de las marcas de tiempo por carácter de ElevenLabs.

- Grupos de 1-3 palabras, grandes, centrados en el tercio inferior.
- La palabra que se está diciendo se colorea (karaoke) y aparece con un pequeño "pop".
- Palabras clave del guion se resaltan siempre en rojo.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

FONT = "Montserrat ExtraBold"
FALLBACK_FONT = "DejaVu Sans"


@dataclass
class Word:
    text: str
    start: float
    end: float


def words_from_alignment(al: dict) -> list[Word]:
    chars = al.get("characters") or []
    st = al.get("character_start_times_seconds") or []
    en = al.get("character_end_times_seconds") or []
    words: list[Word] = []
    buf, ws, we = "", None, None
    for c, s, e in zip(chars, st, en):
        if c.isspace():
            if buf:
                words.append(Word(buf, ws, we))
            buf, ws, we = "", None, None
            continue
        if not buf:
            ws = s
        buf += c
        we = e
    if buf:
        words.append(Word(buf, ws, we))
    return words


def norm(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^\w]", "", s)


def chunk(words: list[Word], max_words: int = 3, max_chars: int = 18) -> list[list[Word]]:
    groups: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        if cur and (len(cur) >= max_words or len(" ".join(x.text for x in cur + [w])) > max_chars):
            groups.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.,;:!?…]$", w.text):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def _ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(t: str) -> str:
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


WHITE, YELLOW, RED = "&H00FFFFFF&", "&H0000E1FF&", "&H004040FF&"


def build_ass(words: list[Word], highlight: list[str], out: Path, offset: float = 0.0,
              font: str = FONT, total_duration: float | None = None, label: str = "Recreación ilustrativa · IA",
              captions: list[tuple[float, float, str]] | None = None) -> int:
    hl = {norm(h) for hw in highlight for h in hw.split()}
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Sub,{font},80,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,-1,0,0,0,100,100,1,0,1,7,3,2,60,60,560,1
Style: Caption,{font},62,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,8,0,1,0,4,8,60,60,330,1
Style: Label,{font},34,&H80FFFFFF,&H80FFFFFF,&H64000000,&H00000000,0,0,0,0,100,100,1,0,1,2,0,9,40,40,70,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    groups = chunk(words)
    for gi, g in enumerate(groups):
        g_end = groups[gi + 1][0].start if gi + 1 < len(groups) else g[-1].end + 0.6
        g_end = min(g_end, g[-1].end + 0.8)
        for wi, w in enumerate(g):
            start = w.start
            end = g[wi + 1].start if wi + 1 < len(g) else g_end
            parts = []
            for wj, x in enumerate(g):
                base = RED if norm(x.text) in hl else WHITE
                col = YELLOW if wj == wi and base == WHITE else base
                parts.append(f"{{\\c{col}}}{_esc(x.text.upper())}")
            pop = "{\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            lines.append(f"Dialogue: 0,{_ts(start + offset)},{_ts(end + offset)},Sub,,0,0,0,,{pop}{' '.join(parts)}")
    for st, du, txt in captions or []:
        # rótulo con fundido y ligero desplazamiento (animación generada por código)
        anim = "{\\fad(350,350)\\move(540,360,540,330)}"
        lines.append(f"Dialogue: 2,{_ts(st + 0.2)},{_ts(st + min(du, 3.2))},Caption,,0,0,0,,{anim}{_esc(txt.upper())}")
    if label and total_duration:
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(total_duration)},Label,,0,0,0,,{label}")
    out.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return len(lines)


def find_phrase_start(words: list[Word], phrase: str, from_idx: int) -> int | None:
    """Índice de la primera palabra de `phrase` (3 primeras palabras) a partir de from_idx."""
    target = [norm(t) for t in phrase.split()[:3] if norm(t)]
    if not target:
        return None
    nw = [norm(w.text) for w in words]
    for i in range(from_idx, len(words) - len(target) + 1):
        if nw[i:i + len(target)] == target:
            return i
    return None
