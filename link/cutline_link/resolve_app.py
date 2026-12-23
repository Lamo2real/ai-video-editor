"""Finds DaVinci Resolve on this computer, opens it, and connects to its scripting API."""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .errors import LinkError

NOT_INSTALLED = ("DaVinci Resolve Studio is not installed on this computer. Install it from "
                 "blackmagicdesign.com, then open it once.")
CLOSED = ("DaVinci Resolve is closed. Cutline opens it when there is a video to edit, "
          "or you can open it yourself.")
NO_ANSWER = ("DaVinci Resolve is open but does not let Cutline in. This needs DaVinci Resolve Studio (the free "
             "version can't do it). In Resolve, open Preferences > System > General, set \"External scripting "
             "using\" to Local, save, and restart Resolve. If a message is open in Resolve, close it.")
FREE = ("This is the free version of DaVinci Resolve. Other programs can only edit in DaVinci Resolve Studio. "
        "Install Studio, then try again.")
BAD_PYTHON = ("This computer's Python does not work with DaVinci Resolve. Install the newest Python 3 from "
              "python.org/downloads, then restart Cutline.")
START_SECONDS = 120

# Loads Resolve's library in a throwaway process: a Python it was not made for can crash instead of failing.
_PROBE = """
import importlib.machinery as m, importlib.util as u, sys
s = u.spec_from_file_location("fusionscript", sys.argv[1], loader=m.ExtensionFileLoader("fusionscript", sys.argv[1]))
x = u.module_from_spec(s); s.loader.exec_module(x); x.scriptapp
"""


def has(obj, name: str) -> bool:
    """Resolve answers "yes" to hasattr for any name, so check the listing and that it can be called."""
    return name in dir(obj) and callable(getattr(obj, name, None))


def _layouts() -> list[tuple[Path, Path, Path]]:
    """(program, scripting library, scripting modules) for every place Resolve installs itself."""
    if sys.platform == "darwin":
        api = Path("/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules")
        return [(app, app / "Contents/Libraries/Fusion/fusionscript.so", api) for app in (
            Path("/Applications/DaVinci Resolve/DaVinci Resolve.app"),
            Path("/Applications/DaVinci Resolve Studio.app"),
            Path("/Applications/DaVinci Resolve.app"))]
    if sys.platform == "win32":
        api = (Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
               / "Blackmagic Design/DaVinci Resolve/Support/Developer/Scripting/Modules")
        home = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Blackmagic Design/DaVinci Resolve"
        return [(home / "Resolve.exe", home / "fusionscript.dll", api)]
    home = Path("/opt/resolve")
    return [(home / "bin/resolve", home / "libs/Fusion/fusionscript.so", home / "Developer/Scripting/Modules")]


def find_install() -> tuple[Path, Path, Path] | None:
    return next((x for x in _layouts() if x[0].exists()), None)


def is_running() -> bool:
    if sys.platform == "win32":
        # The full address: Windows would also run a tasklist.exe from the folder the helper was started in.
        command = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe"),
                   "/FI", "IMAGENAME eq Resolve.exe", "/NH"]
    else:
        command = ["pgrep", "-x", "Resolve" if sys.platform == "darwin" else "resolve"]
    if not shutil.which(command[0]):
        return False
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        return False
    return "Resolve.exe" in done.stdout if sys.platform == "win32" else done.returncode == 0


def launch(program: Path) -> None:
    command = ["open", "-a", str(program)] if sys.platform == "darwin" else [str(program)]
    try:
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        raise LinkError("DaVinci Resolve could not be opened. Open it yourself, then try again.") from None


class Connector:
    """Loads Resolve's own scripting library once, then asks it for the running Resolve."""

    def __init__(self):
        self.module = None

    def __call__(self, install):
        if self.module is None:
            self.module = self._load(*install[1:])
        return self.module.scriptapp("Resolve")

    @staticmethod
    def _load(library: Path, modules: Path):
        os.environ.setdefault("RESOLVE_SCRIPT_LIB", str(library))
        os.environ.setdefault("RESOLVE_SCRIPT_API", str(modules.parent))
        try:
            probe = subprocess.run([sys.executable, "-I", "-c", _PROBE, str(library)], capture_output=True, timeout=60,
                                   stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            raise LinkError(BAD_PYTHON) from None
        if probe.returncode != 0:
            raise LinkError(BAD_PYTHON)
        # The same thing Resolve's DaVinciResolveScript.py does, without its Python 2 leftovers.
        loader = importlib.machinery.ExtensionFileLoader("fusionscript", str(library))
        spec = importlib.util.spec_from_file_location("fusionscript", str(library), loader=loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module


class ResolveApp:
    """The parts that touch the computer can be swapped, so tests run without Resolve."""

    def __init__(self, find=find_install, running=is_running, start=launch, connect=None):
        self.find, self.running, self.start = find, running, start
        self.connect = connect or Connector()
        self.handle = None

    def _connected(self, install):
        """The live Resolve object, or None. A handle kept from before Resolve was closed stops answering."""
        try:
            if self.handle is not None and self.handle.GetVersionString():
                return self.handle
        except Exception:  # the bridge raises all sorts once Resolve is gone
            pass
        self.handle = None
        try:
            found = self.connect(install)
            if found is not None and found.GetProductName():
                self.handle = found
        except LinkError:
            raise
        except Exception:
            return None
        return self.handle

    def state(self) -> dict:
        """What the app shows on the Connect step (ResolveState in docs/RESOLVE.md)."""
        state = {"installed": False, "running": False, "ready": False,
                 "studio": None, "version": None, "problem": None}
        install = self.find()
        if not install:
            return {**state, "problem": NOT_INSTALLED}
        state["installed"] = True
        if not self.running():
            self.handle = None
            return {**state, "problem": CLOSED}
        state["running"] = True
        try:
            resolve = self._connected(install)
        except LinkError as e:
            return {**state, "problem": str(e)}
        if resolve is None:
            return {**state, "problem": NO_ANSWER}
        try:
            state["version"] = str(resolve.GetVersionString())
            state["studio"] = "studio" in str(resolve.GetProductName()).lower()
        except Exception:
            self.handle = None
            return {**state, "problem": NO_ANSWER}
        if not state["studio"]:
            return {**state, "problem": FREE}
        return {**state, "ready": True}

    def open(self, check, seconds: float = START_SECONDS, pause: float = 2.0):
        """The Resolve object, starting Resolve first when needed. `check` raises when the job was cancelled."""
        state = self.state()
        if state["installed"] and not state["running"]:
            self.start(self.find()[0])
        else:
            seconds = min(seconds, 15)  # it was open already, so a long wait would not change the answer
        # Right after it starts, Resolve is running but does not answer yet, so keep asking.
        end = time.monotonic() + seconds
        while not state["ready"] and state["installed"] and state["studio"] is not False:
            if time.monotonic() >= end:
                break
            check()
            time.sleep(pause)
            state = self.state()
        if not state["ready"]:
            raise LinkError(state["problem"] or NO_ANSWER)
        return self.handle
