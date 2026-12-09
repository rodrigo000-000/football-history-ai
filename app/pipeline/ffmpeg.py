from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


def run(args: list[str], timeout: int = 1800) -> str:
    p = subprocess.run(["ffmpeg", "-hide_banner", "-y", *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise FFmpegError(p.stderr[-3000:])
    return p.stderr


def probe(path: Path) -> dict:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=120,
    )
    if p.returncode != 0:
        raise FFmpegError(p.stderr)
    return json.loads(p.stdout)


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def volume_stats(path: Path) -> dict:
    err = run(["-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"])
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", err)
    mx = re.search(r"max_volume: (-?[\d.]+) dB", err)
    return {"mean_db": float(mean.group(1)) if mean else -99, "max_db": float(mx.group(1)) if mx else -99}


def black_seconds(path: Path) -> float:
    err = run(["-i", str(path), "-vf", "blackdetect=d=0.3:pix_th=0.08", "-an", "-f", "null", "-"])
    return sum(float(x) for x in re.findall(r"black_duration:([\d.]+)", err))


def leading_black(path: Path, window: float = 6.0) -> float:
    """Segundos de negro al principio del clip (cola de película, fundidos) para saltarlos."""
    err = run(["-t", f"{window}", "-i", str(path), "-vf", "blackdetect=d=0.1:pix_th=0.10", "-an", "-f", "null", "-"])
    end = 0.0
    for st, en in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err):
        if float(st) <= end + 0.05:
            end = float(en)
    return end


def frozen_seconds(path: Path) -> float:
    err = run(["-i", str(path), "-vf", "freezedetect=n=0.003:d=1.5", "-an", "-f", "null", "-"])
    return sum(float(x) for x in re.findall(r"freeze_duration: ([\d.]+)", err))
