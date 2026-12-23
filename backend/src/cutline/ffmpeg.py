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


_PTS = re.compile(r"pts_time:(\d+(?:\.\d+)?)")


def scene_cuts(path: str, seconds: float = 90.0, threshold: float = 0.32) -> list[float]:
    """Times (s) of hard cuts in the first `seconds` of a video, by frame-difference scene detection."""
    err = run(["-t", f"{seconds:.1f}", "-i", path, "-an", "-vf",
               f"scale=160:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"])
    return sorted({round(float(t), 2) for t in _PTS.findall(err)})


def contact_sheet(path: str, duration: float, tiles: int, out: str, landscape: bool,
                  tile_width: int | None = None) -> float:
    """One image of `tiles` frames spread over the video, read left to right, top to bottom.

    Returns the spacing between tiles in seconds (tile k is at about k * spacing)."""
    tiles = max(1, tiles)
    every = max(0.04, duration / tiles)
    cols = 4 if tiles >= 4 else tiles
    rows = -(-tiles // cols)
    width = tile_width or (256 if landscape else 160)
    run(["-i", path, "-an", "-vf",
         f"fps=1/{every:.3f},scale={width}:-2,tile={cols}x{rows}:padding=4:color=white",
         "-frames:v", "1", "-q:v", "5", out])
    return round(every, 3)


# ---- sound ---------------------------------------------------------------------------------------

VOICE_CHAIN = ("highpass=f=80,afftdn=nf=-25,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,"
               "loudnorm=I=-16:TP=-1.5:LRA=11")


def _level(gain: float) -> str:
    """Volume, with a limiter when it is turned up so loud parts do not crackle."""
    return f"volume={gain:.4f}" + (",alimiter=limit=0.95:level=false" if gain > 1 else "")


def voice_wav(src: str, out: str, gain: float, seconds: float) -> None:
    """A recorded voiceover, cleaned, at its level, and never longer than the video."""
    run(["-i", src, "-vn", "-af", f"aresample=48000,{VOICE_CHAIN},atrim=0:{seconds:.3f},"
         f"aresample=48000,{_level(gain)}", "-ac", "2", "-c:a", "pcm_s16le", out])


def clip_wav(src: str, out: str, gain: float) -> None:
    """A clip's own sound at another level. Second 0 of the WAV is second 0 of the clip."""
    run(["-i", src, "-map", "0:a:0", "-af", f"aresample=48000:async=1:first_pts=0,{_level(gain)}",
         "-ac", "2", "-c:a", "pcm_s16le", out])


# ---- the finished video --------------------------------------------------------------------------

def check_video(path: str) -> dict:
    """Reads every frame of a finished MP4. Raises FfmpegError when it is not a playable video."""
    with open(path, "rb") as f:
        if f.read(12)[4:8] != b"ftyp":  # a playlist or another container is never handed to ffmpeg
            raise FfmpegError("not an MP4 file")
    info = probe(path)
    if not (info["duration"] and info["width"] and info["height"]):
        raise FfmpegError("no video in the file")
    run(["-v", "error", "-xerror", "-i", path, "-map", "0:v:0", "-f", "null", "-"])
    return info


def master(path: str, out: str, has_audio: bool) -> None:
    """Final loudness for the platforms. The picture is copied exactly as DaVinci Resolve rendered it."""
    sound = (["-map", "0:a:0", "-af", "loudnorm=I=-14:TP=-1.0:LRA=11,aresample=48000", "-c:a", "aac", "-b:a", "192k"]
             if has_audio else [])
    run(["-i", path, "-map", "0:v:0", "-c:v", "copy", *sound, "-movflags", "+faststart", out])


def poster(path: str, duration: float, out: str) -> None:
    run(["-ss", f"{min(0.5, duration / 2):.2f}", "-i", path, "-frames:v", "1", "-vf", "scale=540:-2",
         "-q:v", "3", out])
