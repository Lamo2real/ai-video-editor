"""Thin wrapper around the ffmpeg binary (bundled via imageio-ffmpeg in Lambda)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from functools import lru_cache


class FfmpegError(RuntimeError):
    pass


@lru_cache(maxsize=None)
def exe() -> str:
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - fall back to PATH for local runs
        found = shutil.which("ffmpeg")
        if not found:
            raise FfmpegError("ffmpeg not found")
        return found


def run(args: list[str], timeout: int = 840, cwd: str | None = None) -> str:
    proc = subprocess.run([exe(), "-hide_banner", "-nostdin", "-y", *args],
                          capture_output=True, text=True, timeout=timeout, cwd=cwd)
    if proc.returncode != 0:
        raise FfmpegError(proc.stderr[-2000:])
    return proc.stderr


_DUR = re.compile(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)")
_VID = re.compile(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})")
_ROT = re.compile(r"(?:rotate\s*:\s*|rotation of )(-?\d+(?:\.\d+)?)")


def probe(path: str) -> dict:
    """Duration, display width/height and whether there is audio, parsed from `ffmpeg -i`."""
    proc = subprocess.run([exe(), "-hide_banner", "-i", path], capture_output=True, text=True)
    err = proc.stderr
    m = _DUR.search(err)
    duration = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else None
    v = _VID.search(err)
    w, h = (int(v[1]), int(v[2])) if v else (None, None)
    r = _ROT.search(err)
    if r and w and abs(round(float(r[1]))) % 180 == 90:
        w, h = h, w
    return {"duration": duration, "width": w, "height": h, "hasAudio": "Audio:" in err}
