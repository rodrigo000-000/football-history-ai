"""Prueba del montaje real con FFmpeg usando clips sintéticos locales (sin APIs)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from app.pipeline import assemble, ffmpeg, qc, subtitles

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg no instalado")


def _clip(path: Path, color: str, secs: float, size="720x1280"):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={size}:rate=24:duration={secs}", "-vf", f"hue=s=0,colorbalance=rs=0.3,drawbox=c={color}@0.3:t=fill",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)


def test_full_assembly(tmp_path):
    n, dur = 10, 5.0
    clips = []
    for i in range(n):
        p = tmp_path / f"c{i}.mp4"
        _clip(p, ["red", "blue", "green"][i % 3], 5.0 if i % 2 else 4.6, "720x1280" if i % 3 else "1280x720")
        clips.append(p)
    narr = tmp_path / "n.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=48",
                    "-af", "volume=0.5", str(narr)], check=True)
    music = tmp_path / "m.mp3"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=20", str(music)], check=True)
    total = n * dur
    norm = [assemble.normalize_clip(c, tmp_path / f"n{i}.mp4", dur + assemble.XFADE) for i, c in enumerate(clips)]
    sections = ["hook"] + ["context"] * 2 + ["story"] * 4 + ["investigation"] * 2 + ["ending"]
    silent = assemble.concat_with_transitions(norm, [dur] * n, sections, tmp_path / "silent.mp4")
    assert abs(ffmpeg.duration(silent) - (total + assemble.XFADE)) < 0.5
    audio = assemble.mix_audio(narr, music, [(music, 3.0)], total, 0.25, -20, tmp_path / "mix.m4a")
    text = " ".join(["palabra"] * 130)
    chars = list(text)
    st = [i * 0.06 for i in range(len(chars))]
    words = subtitles.words_from_alignment({"characters": chars, "character_start_times_seconds": st,
                                            "character_end_times_seconds": [s + 0.06 for s in st]})
    ev = subtitles.build_ass(words, ["palabra"], tmp_path / "s.ass", 0.25, subtitles.FALLBACK_FONT, total)
    final = assemble.final_render(silent, audio, tmp_path / "s.ass", tmp_path, total, tmp_path / "final.mp4")
    rep = qc.video_checks(final, ev, 130)
    assert rep["passed"], rep
    assert rep["resolution"] == "1080x1920"
    th = assemble.thumbnail(tmp_path / "n0.mp4", "EL CASO", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"), tmp_path / "t.jpg")
    assert th.exists()
