"""Montaje automático con FFmpeg: 1080x1920, 30 fps, transiciones, narración, música con
ducking (sidechain), efectos, subtítulos quemados y normalización a -14 LUFS."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.pipeline import ffmpeg

W, H, FPS = 1080, 1920, 30
XFADE = 0.35
TRANSITIONS = {"default": "fade", "section": "fadeblack"}


@dataclass
class Shot:
    clip: Path
    start: float
    duration: float
    section: str
    sfx: Path | None = None


GRADES = {
    "none": [],
    # años 1850-1949: blanco y negro con grano y viñeta (también disimula que el clip es moderno)
    "bw": ["hue=s=0", "eq=contrast=1.18:brightness=-0.03", "noise=alls=14:allf=t", "vignette=PI/4.5"],
    # 1950-1979: color lavado y cálido de película antigua
    "faded": ["eq=saturation=0.45:contrast=1.08:brightness=-0.02",
              "colorbalance=rs=0.08:gs=0.02:bs=-0.08:rh=0.06:bh=-0.06", "noise=alls=10:allf=t", "vignette=PI/5"],
    # moderno: noir con sombras frías y luces cálidas
    "noir": ["eq=saturation=0.6:contrast=1.12:brightness=-0.04",
             "colorbalance=rs=-0.06:bs=0.08:rh=0.07:bh=-0.05", "noise=alls=7:allf=t", "vignette=PI/5"],
}


def grade_for_period(period: str) -> str:
    import re

    years = [int(y) for y in re.findall(r"1[5-9]\d\d|20\d\d", period or "")]
    if not years:
        return "noir"
    y = min(years)
    return "bw" if y < 1950 else ("faded" if y < 1980 else "noir")


def normalize_clip(src: Path, dst: Path, needed: float, grade: str = "none") -> Path:
    """Escala/recorta a 9:16, 30 fps y ajusta la duración. Si el clip es algo corto se
    ralentiza ligeramente (máx. 1,25x); si aún falta, se congela el último fotograma.
    Los clips largos de archivo se toman desde el segundo 0,5 para saltar fundidos."""
    have = ffmpeg.duration(src)
    pre = []
    skip = 0.5 if have > needed + 1.0 else 0.0
    try:
        lead = ffmpeg.leading_black(src)
    except Exception:  # noqa: BLE001
        lead = 0.0
    if lead > skip and have - lead > 1.0:
        skip = lead + 0.1
    if skip:
        pre = ["-ss", f"{skip:.2f}"]
        have -= skip
    # 1) píxeles cuadrados (el material de archivo a veces es anamórfico)
    # 2) fondo: el mismo plano ampliado, desenfocado y oscurecido, cubriendo 1080x1920
    # 3) encima: el plano entero (con un zoom suave de 1,25x como máximo), centrado, sin deformar.
    #    Un plano vertical cubre todo; uno horizontal o 4:3 ya no se recorta a un trozo diminuto.
    zw, zh = int(W * 1.25), int(H * 1.25)
    graph = [
        "[0:v]scale=trunc(iw*sar/2)*2:ih,setsar=1,split[a][b]",
        f"[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
        f"boxblur=10:2,scale={W}:{H},eq=brightness=-0.07:saturation=0.75[bg]",
        f"[b]scale={zw}:{zh}:force_original_aspect_ratio=decrease,crop='min(iw,{W})':'min(ih,{H})'[fg]",
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1",
    ]
    vf: list[str] = []
    if have < needed:
        factor = min(needed / have, 1.25)
        vf.append(f"setpts={factor:.4f}*PTS")
        have *= factor
    vf.append(f"fps={FPS}")
    if have < needed:
        vf.append(f"tpad=stop_mode=clone:stop_duration={needed - have + 0.1:.3f}")
    vf += GRADES.get(grade, [])
    vf += ["format=yuv420p", "setsar=1"]
    fc = ";".join(graph) + "," + ",".join(vf) + "[v]"
    ffmpeg.run([*pre, "-i", str(src), "-filter_complex", fc, "-map", "[v]", "-t", f"{needed:.3f}", "-an",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(dst)])
    return dst


def concat_with_transitions(norm_clips: list[Path], durations: list[float], sections: list[str], dst: Path) -> Path:
    """durations = tiempo visible de cada plano; cada clip normalizado dura duration+XFADE."""
    if len(norm_clips) == 1:
        ffmpeg.run(["-i", str(norm_clips[0]), "-c", "copy", str(dst)])
        return dst
    inputs: list[str] = []
    for c in norm_clips:
        inputs += ["-i", str(c)]
    parts = []
    prev = "[0:v]"
    offset = 0.0
    for k in range(1, len(norm_clips)):
        offset += durations[k - 1]
        kind = TRANSITIONS["section"] if sections[k] != sections[k - 1] else TRANSITIONS["default"]
        out = f"[v{k}]"
        parts.append(f"{prev}[{k}:v]xfade=transition={kind}:duration={XFADE}:offset={offset:.3f}{out}")
        prev = out
    ffmpeg.run([*inputs, "-filter_complex", ";".join(parts), "-map", prev, "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(dst)])
    return dst


def mix_audio(narration: Path, music: Path | None, sfx: list[tuple[Path, float]], total: float,
              narration_delay: float, music_db: float, dst: Path) -> Path:
    inputs = ["-i", str(narration)]
    filters = [f"[0:a]adelay={int(narration_delay * 1000)}:all=1,apad,atrim=0:{total:.3f},asplit=2[nar][key]"]
    mix = ["[nar]"]
    idx = 1
    if music:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
        filters.append(
            f"[{idx}:a]atrim=0:{total:.3f},volume={music_db}dB,afade=t=in:d=1,afade=t=out:st={max(total - 2, 0):.3f}:d=2[mus]"
        )
        filters.append("[mus][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
        mix.append("[duck]")
        idx += 1
    else:
        filters.append("[key]anullsink")
    for path, at in sfx:
        inputs += ["-i", str(path)]
        filters.append(f"[{idx}:a]volume=-14dB,afade=t=out:st=3.5:d=1,adelay={int(at * 1000)}:all=1[s{idx}]")
        mix.append(f"[s{idx}]")
        idx += 1
    filters.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:dropout_transition=0,"
                   f"atrim=0:{total:.3f},loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    ffmpeg.run([*inputs, "-filter_complex", ";".join(filters), "-map", "[aout]", "-ar", "48000",
                "-c:a", "aac", "-b:a", "192k", str(dst)])
    return dst


def final_render(video: Path, audio: Path, ass: Path, fonts_dir: Path, total: float, dst: Path) -> Path:
    vf = (f"ass={ass.as_posix()}:fontsdir={fonts_dir.as_posix()},"
          f"fade=t=out:st={total - 0.6:.3f}:d=0.6,format=yuv420p")
    ffmpeg.run(["-i", str(video), "-i", str(audio), "-vf", vf, "-map", "0:v", "-map", "1:a",
                "-t", f"{total:.3f}", "-r", str(FPS), "-c:v", "libx264", "-profile:v", "high", "-preset", "medium",
                "-crf", "18", "-maxrate", "16M", "-bufsize", "32M", "-pix_fmt", "yuv420p",
                "-c:a", "copy", "-movflags", "+faststart", str(dst)])
    return dst


def thumbnail(image: Path, text: str, font_file: Path | None, dst: Path) -> Path:
    safe = text.replace(":", "\\:").replace("'", "’")
    font = f":fontfile={font_file.as_posix()}" if font_file and font_file.exists() else ""
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},eq=brightness=-0.08:contrast=1.1,"
          f"drawbox=y=ih*0.62:h=ih*0.2:w=iw:color=black@0.55:t=fill,"
          f"drawtext=text='{safe}'{font}:fontsize=120:fontcolor=white:borderw=6:bordercolor=black:"
          f"x=(w-text_w)/2:y=h*0.66")
    ffmpeg.run(["-i", str(image), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(dst)])
    return dst
