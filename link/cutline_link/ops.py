"""Runs the extra DaVinci steps the AI added to an edit. This file is the security boundary.

The AI reads other people's words (speech, file names), so an op may have been written by an attacker.
Only the methods in allowlist.json run, and each one checks its own arguments: known names, plain
numbers in range, short text. Nothing here can name a file, run a script, or reach another project.
A bad op is reported and skipped; it never stops the video.
"""
from __future__ import annotations

import json
import math
import pkgutil
import re

from . import look
from .errors import LinkError
from .resolve_app import has

ALLOWLIST: dict[str, list[str]] = json.loads(pkgutil.get_data("cutline_link", "allowlist.json"))

MAX_OPS, MAX_ARGS, MAX_JSON = 60, 8, 2000
MAX_NUMBER = 10000

FIELDS = {"item": {"do", "shot", "call", "args"}, "graph": {"do", "shot", "call", "args"},
          "timeline": {"do", "call", "args"}, "project": {"do", "call", "args"},
          "fusion": {"do", "shot", "tool", "inputs", "keys"}}


class Refused(Exception):
    """This op may not run. The message goes back to the AI, so it names the problem."""


# --- checks for single values --------------------------------------------------------------------

def number(lo: float, hi: float, whole: bool = False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
            raise Refused("expected a number")
        if not lo <= v <= hi:
            raise Refused(f"the number must be between {lo} and {hi}")
        if whole and v != int(v):
            raise Refused("expected a whole number")
        return int(v) if whole else v
    return check


def flag(v):
    if not isinstance(v, bool):
        raise Refused("expected true or false")
    return v


_PATH = re.compile(r"^\s*[/~]|\\|\.\.[/\\]|://|^\s*[A-Za-z]:/"
                   r"|\.(?:lua|py|setting|comp|drx|cube|dctl|fuse|drfx|exe|sh|bat)\b", re.I)


def text(limit: int = 200, lines: bool = False):
    def check(v):
        if not isinstance(v, str) or len(v) > limit:
            raise Refused(f"expected text of at most {limit} characters")
        if _PATH.search(v):
            raise Refused("text that looks like a file or a web address is not allowed")
        if v.lstrip()[:1] in ("=", ":"):
            raise Refused("text that starts like an expression is not allowed")
        if any(ord(c) < 32 and not (lines and c == "\n") for c in v):
            raise Refused("control characters are not allowed")
        return v
    return check


def one_of(*names):
    def check(v):
        if not isinstance(v, str) or v not in names:
            raise Refused("expected one of " + ", ".join(names))
        return v
    return check


def record(fields: dict, required=()):
    def check(v):
        if not isinstance(v, dict) or not v:
            raise Refused("expected named values")
        for k in v:
            if k not in fields:
                raise Refused(f"unknown name {str(k)[:40]!r}")
        for k in required:
            if k not in v:
                raise Refused(f"{k} is missing")
        return {k: fields[k](x) for k, x in v.items()}
    return check


# --- what each method accepts --------------------------------------------------------------------

_WIDE = number(-4 * look.W, 4 * look.W)
_TALL = number(-4 * look.H, 4 * look.H)
_EDGE = number(0, 8192)
PROPERTIES = {
    "Pan": _WIDE, "Tilt": _TALL, "ZoomX": number(0, 100), "ZoomY": number(0, 100), "ZoomGang": flag,
    "RotationAngle": number(-360, 360), "AnchorPointX": _WIDE, "AnchorPointY": _TALL,
    "Pitch": number(-1.5, 1.5), "Yaw": number(-1.5, 1.5), "FlipX": flag, "FlipY": flag,
    "CropLeft": _EDGE, "CropRight": _EDGE, "CropTop": _EDGE, "CropBottom": _EDGE,
    "CropSoftness": number(-100, 100), "CropRetain": flag, "DynamicZoomEase": number(0, 3, True),
    "CompositeMode": number(0, 31, True), "Opacity": number(0, 100), "Distortion": number(-1, 1),
    "RetimeProcess": number(0, 3, True), "MotionEstimation": number(0, 6, True),
    "Scaling": number(0, 4, True), "ResizeFilter": number(0, 15, True),
}
CLIP_COLORS = ("Orange", "Apricot", "Yellow", "Lime", "Olive", "Green", "Teal", "Navy", "Blue", "Purple",
               "Violet", "Pink", "Tan", "Beige", "Brown", "Chocolate")
MARKER_COLORS = ("Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia", "Rose", "Lavender",
                 "Sky", "Mint", "Lemon", "Sand", "Cocoa", "Cream")
_MARKER = [number(0, 100000, True), one_of(*MARKER_COLORS), text(), text(), number(1, 1000, True)]
_VOICE = record({"isEnabled": flag, "amount": number(0, 100, True)}, ("isEnabled",))


def _each(*checks):
    def check(args):
        if len(args) != len(checks):
            raise Refused(f"expected {len(checks)} arguments")
        return [c(a) for c, a in zip(checks, args)]
    return check


def _property(args):
    if len(args) == 1:
        return [record(PROPERTIES)(args[0])]
    if len(args) != 2:
        raise Refused("expected a property name and a value")
    name = one_of(*PROPERTIES)(args[0])
    return [name, PROPERTIES[name](args[1])]


def _rgb(lo: float, hi: float):
    """Resolve wants "0.5 0.4 0.2". A list of three, or one number for all three, is accepted too."""
    def check(v):
        if isinstance(v, str):
            try:
                v = [float(x) for x in v.split()]
            except ValueError:
                raise Refused("expected three numbers") from None
        elif not isinstance(v, list):
            v = [v] * 3
        if len(v) != 3:
            raise Refused("expected three numbers")
        return " ".join(f"{number(lo, hi)(x):.6g}" for x in v)
    return check


def _saturation(v):
    if isinstance(v, str):
        try:
            v = float(v)
        except ValueError:
            raise Refused("expected a number") from None
    return f"{number(0, 4)(v):.6g}"


def _cdl(args):
    if len(args) != 1:
        raise Refused("expected one set of colour values")
    grade = record({"NodeIndex": lambda v: one_of("1")(str(v)), "Slope": _rgb(0, 4), "Offset": _rgb(-1, 1),
                    "Power": _rgb(0.1, 4), "Saturation": _saturation})(args[0])
    return [{"NodeIndex": "1", "Slope": "1 1 1", "Offset": "0 0 0", "Power": "1 1 1", "Saturation": "1", **grade}]


def _setting(args):
    # The only documented project setting that changes the picture but not its size, speed or output.
    if len(args) != 2 or args[0] != "superScale":
        raise Refused("only superScale can be changed")
    return ["superScale", number(0, 4, True)(args[1])]


def _track_on(args):
    kind, index, on = _each(one_of("audio", "video"), number(1, 50, True), flag)(args)
    if kind == "video" and not on:
        raise Refused("the video track must stay on")
    return [kind, index, on]


_FRAMES = number(0, 60, True)
METHODS = {
    "item": {
        "SetProperty": _property, "SetCDL": _cdl, "Stabilize": _each(), "SmartReframe": _each(),
        "SetVoiceIsolationState": _each(_VOICE),
        "SetFades": _each(record({"FadeIn": _FRAMES, "FadeOut": _FRAMES})),
        "AddTransition": _each(record({
            "type": text(60), "category": one_of("simple", "audio"), "position": one_of("start", "end"),
            "alignment": one_of("left", "center", "right"), "duration": number(1, 30, True)},
            ("type", "category", "position", "alignment"))),
        "SetClipColor": _each(one_of(*CLIP_COLORS)), "ClearClipColor": _each(), "AddMarker": _each(*_MARKER),
        "DeleteMarkersByColor": _each(one_of("All", *MARKER_COLORS)), "AddFlag": _each(one_of(*MARKER_COLORS)),
        "ClearFlags": _each(one_of("All", *MARKER_COLORS)),
    },
    "graph": {"SetNodeEnabled": _each(number(1, 50, True), flag), "ResetAllGrades": _each()},
    "timeline": {
        "SetTrackName": _each(one_of("audio", "video"), number(1, 50, True), text(60)),
        "SetTrackEnable": _track_on, "SetVoiceIsolationState": _each(number(1, 50, True), _VOICE),
        "AddMarker": _each(*_MARKER), "DeleteMarkersByColor": _each(one_of("All", *MARKER_COLORS)),
    },
    "project": {"SetSetting": _setting},
}

# --- Fusion tools --------------------------------------------------------------------------------

_INPUT = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,63}")
# Every Fusion tool has inputs that hold scripts, and some hold paths. Size inputs could ask for a picture
# too big for the computer's memory.
_BAD_INPUT = re.compile(r"script|execut|express|command|path|file|macro|lua|python", re.I)
_FIXED_INPUTS = {"width", "height", "depth", "useframeformatsettings", "globalin", "globalout", "pixelaspect",
                 "processmode", "input", "background", "foreground", "effectmask", "source"}
# Text is only accepted where the tool shows it or picks from its own list.
_TEXT_INPUTS = {"StyledText": text(300, lines=True)}
_CHOICE = re.compile(r"[A-Za-z][A-Za-z0-9 _+-]{0,59}")
_CHOICE_INPUTS = {"Font", "Style", "Filter", "ApplyMode", "Operator", "Type"}
_HEAVY = re.compile(r"blursize|passes|iteration|samples|quality|copies", re.I)
_SIZES = re.compile(r"size|amount|length|radius", re.I)  # slow, or too big for the memory, when extreme
OVERLAYS = {"TextPlus", "Background"}  # pictures of their own, laid over the shot


def _input_name(name):
    if not isinstance(name, str) or not _INPUT.fullmatch(name) or _BAD_INPUT.search(name) \
            or name.lower() in _FIXED_INPUTS:
        raise Refused(f"the setting {str(name)[:40]!r} is not allowed")
    return name


def _limit(name: str):
    if _HEAVY.search(name):
        return number(0, 200)
    return number(-50, 50) if _SIZES.search(name) else number(-MAX_NUMBER, MAX_NUMBER)


def _input_value(name: str, v):
    if isinstance(v, str):
        if name in _TEXT_INPUTS:
            return _TEXT_INPUTS[name](v)
        if name in _CHOICE_INPUTS and _CHOICE.fullmatch(v):
            return v
        raise Refused(f"{name} can't be set to that text")
    if isinstance(v, list):
        if len(v) != 2:
            raise Refused(f"{name} needs two numbers for a position")
        x, y = (number(-10, 10)(p) for p in v)
        return {1: x, 2: y}
    return _limit(name)(v)


def _keys(name: str, v):
    if not isinstance(v, list) or not 1 <= len(v) <= 100:
        raise Refused(f"{name} needs 1 to 100 keys")
    out = []
    for key in v:
        if not isinstance(key, list) or len(key) != 2:
            raise Refused(f"each key of {name} is [seconds, value]")
        out.append([number(0, 60)(key[0]), _limit(name)(key[1])])
    return out


def check(op) -> dict:
    """The op with every value checked, or Refused. Touches nothing in Resolve."""
    if not isinstance(op, dict):
        raise Refused("not an op")
    try:
        if len(json.dumps(op, allow_nan=False)) > MAX_JSON:
            raise Refused(f"longer than {MAX_JSON} characters")
    except (TypeError, ValueError, RecursionError):
        raise Refused("not plain data") from None
    kind = op.get("do")
    if not isinstance(kind, str) or kind not in FIELDS:
        raise Refused("unknown kind of op")
    if set(op) - FIELDS[kind]:
        raise Refused("unknown field")
    if "shot" in FIELDS[kind] and not (isinstance(op.get("shot"), str) and op["shot"]):
        raise Refused("shot is missing")
    if kind == "fusion":
        tool = op.get("tool")
        if not isinstance(tool, str) or tool not in ALLOWLIST["fusionTools"]:
            raise Refused("this Fusion tool is not allowed")
        inputs, keys = op.get("inputs") or {}, op.get("keys") or {}
        if not isinstance(inputs, dict) or not isinstance(keys, dict):
            raise Refused("inputs and keys must be named values")
        return {**op, "inputs": {_input_name(k): _input_value(k, v) for k, v in inputs.items()},
                "keys": {_input_name(k): _keys(k, v) for k, v in keys.items()}}
    call, args = op.get("call"), op.get("args", [])
    if not isinstance(call, str) or call not in ALLOWLIST[kind] or call not in METHODS[kind]:
        raise Refused("this step is not allowed")
    if not isinstance(args, list) or len(args) > MAX_ARGS:
        raise Refused(f"args must be a list of at most {MAX_ARGS}")
    return {**op, "args": METHODS[kind][call](args)}


# --- running -------------------------------------------------------------------------------------

class Runner:
    """Runs a project's ops against the timeline that was just built, and remembers how each one went.
    An op for a shot that no longer exists is skipped and counts as fine."""

    def __init__(self, ops):
        self.ops, self.errors = [], []
        for i, op in enumerate(ops if isinstance(ops, list) else []):
            clean, error = None, None
            try:
                if i >= MAX_OPS:
                    raise Refused(f"only the first {MAX_OPS} steps run")
                clean = check(op)
            except Refused as e:
                error = f"Not allowed: {e}."
            self.ops.append(clean)
            self.errors.append(error)

    def _try(self, index: int, action) -> None:
        try:
            action()
        except Refused as e:
            self.errors[index] = self.errors[index] or f"{e}."
        except LinkError:
            raise  # the composition itself is broken, not just this op
        except Exception as e:  # whatever Resolve throws must not stop the video
            self.errors[index] = self.errors[index] or f"DaVinci Resolve refused this step ({type(e).__name__})."

    def fusion(self, composition, shot_id: str) -> None:
        """Between the framing and the captions of one shot's composition."""
        for i, op in enumerate(self.ops):
            if op and op["do"] == "fusion" and op["shot"] in (shot_id, "all"):
                self._try(i, lambda op=op: _add_tool(composition, op))

    def rest(self, project, timeline, shots: list[dict], check_in=lambda: None) -> None:
        """Everything else, in the order it was written, once all shots are in place. `check_in` raises
        when the person cancelled: stabilizing 40 shots takes minutes."""
        for i, op in enumerate(self.ops):
            if not op or op["do"] == "fusion":
                continue
            if op["do"] in ("timeline", "project"):
                target = timeline if op["do"] == "timeline" else project
                self._try(i, lambda t=target, op=op: _call(t, op))
                continue
            for shot in shots:
                if op["shot"] in (shot["id"], "all"):
                    check_in()
                    self._try(i, lambda s=shot, op=op: _call(_target(s, op), op))

    def results(self) -> list[dict]:
        return [{"index": i, "ok": e is None, "error": e} for i, e in enumerate(self.errors)]


def _target(shot: dict, op: dict):
    if op["do"] == "graph":
        graph = shot["item"].GetNodeGraph()
        if graph is None:
            raise Refused("This shot has no colour nodes")
        return graph
    sound = op["call"] == "SetVoiceIsolationState" or (
        op["call"] == "AddTransition" and op["args"][0]["category"] == "audio")
    if sound and shot["sound"] is None:
        raise Refused("This shot has no sound of its own")
    return shot["sound"] if sound else shot["item"]


def _call(target, op: dict) -> None:
    if not has(target, op["call"]):
        raise Refused(f"This version of DaVinci Resolve does not have {op['call']}")
    if not getattr(target, op["call"])(*op["args"]):
        raise Refused(f"DaVinci Resolve said no to {op['call']}")


def _input_names(tool):
    """The tool's own list of settings, or None when it can't be read."""
    try:
        return {i.GetAttrs()["INPS_ID"] for i in tool.GetInputList().values()} or None
    except Exception:
        return None


def _add_tool(c, op: dict) -> None:
    tool = c.add(op["tool"])
    if tool is None:
        raise Refused(f"This version of DaVinci Resolve does not have {op['tool']}")
    known = _input_names(tool)
    wrong = [n for n in [*op["inputs"], *op["keys"]] if known is not None and n not in known]
    overlay = op["tool"] in OVERLAYS
    if wrong or not (overlay or c.connect(tool, ["Input", "Source"], c.last)):
        tool.Delete()
        raise Refused(f"{op['tool']} has no setting called {wrong[0]}" if wrong
                      else f"{op['tool']} could not be connected")
    try:
        if overlay:
            c.canvas(tool)
        for name, value in op["inputs"].items():
            tool.SetInput(name, value)
        for name, keys in op["keys"].items():
            c.animate(tool, name, look.key_values(keys, c.frames))
    finally:  # a connected tool stays in the chain, even when one of its settings failed
        if overlay:
            c.over(tool)
        else:
            c.last = tool
