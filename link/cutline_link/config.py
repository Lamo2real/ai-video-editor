"""Where Cutline Link keeps its token, downloads and log on this computer."""
from __future__ import annotations

import array
import json
import os
import pkgutil
import re
import shutil
import sys
import time
import wave
from pathlib import Path

from .errors import LinkError

DEFAULT_SERVER = "https://d17onkfp56yix1.cloudfront.net"
NAME = "Cutline Link"
BUNDLED_GAIN = 0.7  # the sound effects were recorded at the usual level
CACHE_DAYS = 30
CACHE_BYTES = 40 * 1024 ** 3
FONTS = ("Montserrat-Bold.ttf", "Montserrat-ExtraBold.ttf")


def os_name() -> str:
    return {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux")


def folder() -> Path:
    """CUTLINE_LINK_HOME is for tests and for running two copies during development."""
    override = os.environ.get("CUTLINE_LINK_HOME")
    if override:
        base = Path(override)
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / NAME
    elif sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / NAME
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "cutline-link"
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base


def cache() -> Path:
    path = folder() / "cache"
    path.mkdir(exist_ok=True)
    return path


# --- pairing -------------------------------------------------------------------------------------

def _pairing_file() -> Path:
    return folder() / "link.json"


def load() -> dict | None:
    """{"server", "token"}, or None when this computer is not paired."""
    try:
        data = json.loads(_pairing_file().read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and isinstance(data.get("token"), str) and isinstance(data.get("server"), str):
        return data
    return None


def save(server: str, token: str) -> None:
    """Only this user may read the file, from the moment it exists."""
    temp = folder() / "link.json.new"
    if temp.exists():
        temp.unlink()
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        json.dump({"server": server, "token": token}, f)
    os.replace(temp, _pairing_file())


def forget(token: str | None = None) -> None:
    """Remove the pairing. With a token: only if that one is still stored, so a helper that was just
    replaced cannot throw away the new pairing."""
    data = load()
    if token is not None and data and data["token"] != token:
        return
    try:
        _pairing_file().unlink()
    except FileNotFoundError:
        pass


# --- one helper per computer ---------------------------------------------------------------------

class RunLock:
    """Held while `run` is working. The system releases it even when the program is killed."""

    def __init__(self):
        self.file = None

    def acquire(self) -> bool:
        f = open(folder() / "run.lock", "a+")
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.file = f
        return True

    def release(self) -> None:
        if self.file:
            self.file.close()
            self.file = None


# --- downloads -----------------------------------------------------------------------------------

def safe_name(value: object, what: str = "id") -> str:
    """Ids come from the network and become file names, so only plain characters pass."""
    text = str(value)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", text):
        raise LinkError(f"The job from Cutline has a {what} this computer can't use. Update Cutline and try again.")
    return text


def media_folder(project_id: str) -> Path:
    path = cache() / "media" / safe_name(project_id, "project id")
    path.mkdir(parents=True, exist_ok=True)
    os.utime(path)
    return path


def prune(keep: str | None = None, days: float = CACHE_DAYS, limit: int = CACHE_BYTES) -> None:
    """Delete the downloads of videos not touched for a while, oldest first. Resolve shows their old
    projects as offline until the video is rebuilt, which downloads the clips again."""
    root = cache() / "media"
    if not root.is_dir():
        return
    found = []
    for path in root.iterdir():
        if path.is_dir() and not path.is_symlink():
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
            found.append((path.stat().st_mtime, size, path))
    total = sum(size for _, size, _ in found)
    for used, size, path in sorted(found, key=lambda x: x[0]):
        if path.name == keep:
            continue
        if used < time.time() - days * 86400 or total > limit:
            shutil.rmtree(path, ignore_errors=True)
            total -= size


# --- bundled files -------------------------------------------------------------------------------

def asset(name: str) -> Path:
    """A bundled file as a real file: inside the .pyz it has no path Resolve could open."""
    data = pkgutil.get_data("cutline_link", "assets/" + name)
    path = cache() / "assets" / os.path.basename(name)
    if not path.is_file() or path.read_bytes() != data:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
    return path


def effect(name: str, gain: float) -> Path:
    """A bundled sound effect at a level. Each level has its own file, because Resolve keeps using the file it
    imported first."""
    source, gain = asset(f"{name}.wav"), gain / BUNDLED_GAIN
    if abs(gain - 1) < 0.001:
        return source
    path = source.with_name(f"{name}-{round(gain * 1000)}.wav")
    if not path.is_file():
        with wave.open(str(source), "rb") as f:
            params, data = f.getparams(), array.array("h", f.readframes(f.getnframes()))
        if sys.byteorder == "big":
            data.byteswap()
        data = array.array("h", (max(-32768, min(32767, round(v * gain))) for v in data))
        if sys.byteorder == "big":
            data.byteswap()
        temp = path.with_name(path.name + ".part")
        with wave.open(str(temp), "wb") as f:
            f.setparams(params)
            f.writeframes(data.tobytes())
        os.replace(temp, path)
    return path


def install_fonts(target: Path | None = None) -> None:
    """Text+ only sees installed fonts. On macOS a copy in the person's own font folder is enough;
    elsewhere captions fall back to a font that comes with Resolve."""
    if target is None:
        if sys.platform != "darwin" or os.environ.get("CUTLINE_LINK_HOME"):
            return  # a test or development copy leaves the person's fonts alone
        target = Path.home() / "Library" / "Fonts"
    try:
        target.mkdir(parents=True, exist_ok=True)
        for name in FONTS:
            if not (target / name).exists():
                shutil.copyfile(asset("fonts/" + name), target / name)
    except OSError:
        pass  # captions still work with the fallback font
