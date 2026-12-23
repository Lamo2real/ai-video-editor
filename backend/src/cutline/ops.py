"""Extra DaVinci steps ("ops") the AI may add to an edit. The format is in docs/RESOLVE.md.

The AI reads other people's words (speech, file names), so an op is untrusted input. This check runs before
an op is saved, so the AI can be told what is wrong. The helper on the person's computer checks everything
again (link/cutline_link/ops.py) and is the security boundary: when a rule changes, change it in both.
allowlist.json is the same file in both places (a test compares them).
"""
from __future__ import annotations

import json
import math
import re
from importlib.resources import files

ALLOWLIST: dict[str, list[str]] = json.loads(files("cutline").joinpath("allowlist.json").read_text("utf-8"))

MAX_OPS, MAX_ARGS, MAX_JSON = 60, 8, 2000
MAX_NUMBER = 10000
FIELDS = {"item": {"do", "shot", "call", "args"}, "graph": {"do", "shot", "call", "args"},
          "timeline": {"do", "call", "args"}, "project": {"do", "call", "args"},
          "fusion": {"do", "shot", "tool", "inputs", "keys"}}


class OpError(ValueError):
    """What is wrong with an op, in words the AI can act on."""


# ---- single values -------------------------------------------------------------------------------

def _number(lo: float, hi: float, whole: bool = False):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise OpError("expected a number")
        if not lo <= v <= hi:
            raise OpError(f"the number must be between {lo} and {hi}")
        if whole and v != int(v):
            raise OpError("expected a whole number")
    return check


def _flag(v):
    if not isinstance(v, bool):
        raise OpError("expected true or false")


_PATH = re.compile(r"^\s*[/~]|\\|\.\.[/\\]|://|^\s*[A-Za-z]:/"
                   r"|\.(?:lua|py|setting|comp|drx|cube|dctl|fuse|drfx|exe|sh|bat)\b", re.I)


def _text(limit: int = 200, lines: bool = False):
    def check(v):
        if not isinstance(v, str) or len(v) > limit:
            raise OpError(f"expected text of at most {limit} characters")
        if _PATH.search(v):
            raise OpError("text that looks like a file or a web address is not allowed")
        if v.lstrip()[:1] in ("=", ":"):
            raise OpError("text that starts like an expression is not allowed")
        if any(ord(ch) < 32 and not (lines and ch == "\n") for ch in v):
            raise OpError("control characters are not allowed")
    return check


def _one_of(*names):
    def check(v):
        if not isinstance(v, str) or v not in names:
            raise OpError("expected one of " + ", ".join(names))
    return check


def _record(fields: dict, required=()):
    def check(v):
        if not isinstance(v, dict) or not v:
            raise OpError("expected named values")
        for k in v:
            if k not in fields:
                raise OpError(f"unknown name {str(k)[:40]!r}")
        for k in required:
            if k not in v:
                raise OpError(f"{k} is missing")
        for k, x in v.items():
            fields[k](x)
    return check


# ---- what each method accepts --------------------------------------------------------------------

_WIDE, _TALL, _EDGE = _number(-4320, 4320), _number(-7680, 7680), _number(0, 8192)
PROPERTIES = {
    "Pan": _WIDE, "Tilt": _TALL, "ZoomX": _number(0, 100), "ZoomY": _number(0, 100), "ZoomGang": _flag,
    "RotationAngle": _number(-360, 360), "AnchorPointX": _WIDE, "AnchorPointY": _TALL,
    "Pitch": _number(-1.5, 1.5), "Yaw": _number(-1.5, 1.5), "FlipX": _flag, "FlipY": _flag,
    "CropLeft": _EDGE, "CropRight": _EDGE, "CropTop": _EDGE, "CropBottom": _EDGE,
    "CropSoftness": _number(-100, 100), "CropRetain": _flag, "DynamicZoomEase": _number(0, 3, True),
    "CompositeMode": _number(0, 31, True), "Opacity": _number(0, 100), "Distortion": _number(-1, 1),
    "RetimeProcess": _number(0, 3, True), "MotionEstimation": _number(0, 6, True),
    "Scaling": _number(0, 4, True), "ResizeFilter": _number(0, 15, True),
}
CLIP_COLORS = ("Orange", "Apricot", "Yellow", "Lime", "Olive", "Green", "Teal", "Navy", "Blue", "Purple",
               "Violet", "Pink", "Tan", "Beige", "Brown", "Chocolate")
MARKER_COLORS = ("Blue", "Cyan", "Green", "Yellow", "Red", "Pink", "Purple", "Fuchsia", "Rose", "Lavender",
                 "Sky", "Mint", "Lemon", "Sand", "Cocoa", "Cream")


def _each(*checks):
    def check(args):
        if len(args) != len(checks):
            raise OpError(f"expected {len(checks)} arguments")
        for one, a in zip(checks, args):
            one(a)
    return check


def _property(args):
    if len(args) == 1:
        return _record(PROPERTIES)(args[0])
    if len(args) != 2:
        raise OpError("expected a property name and a value")
    _one_of(*PROPERTIES)(args[0])
    PROPERTIES[args[0]](args[1])


def _numbers(v, count: int, lo: float, hi: float):
    """Resolve takes "1.1 1 0.9". A list, or one number for all, is fine too."""
    if isinstance(v, str):
        try:
            v = [float(x) for x in v.split()]
        except ValueError:
            raise OpError("expected numbers") from None
    elif not isinstance(v, list):
        v = [v] * count
    if len(v) != count:
        raise OpError(f"expected {count} numbers")
    for x in v:
        _number(lo, hi)(x)


def _first_node(v):
    if str(v) != "1":
        raise OpError("only node 1 exists")


_CDL = _record({"NodeIndex": _first_node, "Slope": lambda v: _numbers(v, 3, 0, 4),
                "Offset": lambda v: _numbers(v, 3, -1, 1), "Power": lambda v: _numbers(v, 3, 0.1, 4),
                "Saturation": lambda v: _numbers(v, 1, 0, 4)})


def _setting(args):
    if len(args) != 2 or args[0] != "superScale":
        raise OpError("only superScale can be changed")
    _number(0, 4, True)(args[1])


def _track_on(args):
    _each(_one_of("audio", "video"), _number(1, 50, True), _flag)(args)
    if args[0] == "video" and not args[2]:
        raise OpError("the video track must stay on")


_MARKER = _each(_number(0, 100000, True), _one_of(*MARKER_COLORS), _text(), _text(), _number(1, 1000, True))
_VOICE = _record({"isEnabled": _flag, "amount": _number(0, 100, True)}, ("isEnabled",))
_FRAMES = _number(0, 60, True)
_TRANSITION = _record({"type": _text(60), "category": _one_of("simple", "audio"), "position": _one_of("start", "end"),
                       "alignment": _one_of("left", "center", "right"), "duration": _number(1, 30, True)},
                      ("type", "category", "position", "alignment"))
METHODS = {
    "item": {
        "SetProperty": _property, "SetCDL": _each(_CDL), "Stabilize": _each(), "SmartReframe": _each(),
        "SetVoiceIsolationState": _each(_VOICE), "SetFades": _each(_record({"FadeIn": _FRAMES, "FadeOut": _FRAMES})),
        "AddTransition": _each(_TRANSITION), "SetClipColor": _each(_one_of(*CLIP_COLORS)), "ClearClipColor": _each(),
        "AddMarker": _MARKER, "DeleteMarkersByColor": _each(_one_of("All", *MARKER_COLORS)),
        "AddFlag": _each(_one_of(*MARKER_COLORS)), "ClearFlags": _each(_one_of("All", *MARKER_COLORS)),
    },
    "graph": {"SetNodeEnabled": _each(_number(1, 50, True), _flag), "ResetAllGrades": _each()},
    "timeline": {
        "SetTrackName": _each(_one_of("audio", "video"), _number(1, 50, True), _text(60)),
        "SetTrackEnable": _track_on, "SetVoiceIsolationState": _each(_number(1, 50, True), _VOICE),
        "AddMarker": _MARKER, "DeleteMarkersByColor": _each(_one_of("All", *MARKER_COLORS)),
    },
    "project": {"SetSetting": _setting},
}

# ---- Fusion tools --------------------------------------------------------------------------------

_INPUT = re.compile(r"[A-Za-z][A-Za-z0-9_.]{0,63}")
_BAD_INPUT = re.compile(r"script|execut|express|command|path|file|macro|lua|python", re.I)
_FIXED_INPUTS = {"width", "height", "depth", "useframeformatsettings", "globalin", "globalout", "pixelaspect",
                 "processmode", "input", "background", "foreground", "effectmask", "source"}
_CHOICE = re.compile(r"[A-Za-z][A-Za-z0-9 _+-]{0,59}")
_CHOICE_INPUTS = {"Font", "Style", "Filter", "ApplyMode", "Operator", "Type"}
_HEAVY = re.compile(r"blursize|passes|iteration|samples|quality|copies", re.I)
_SIZES = re.compile(r"size|amount|length|radius", re.I)  # slow, or too big for the memory, when extreme


def _input_name(name) -> None:
    if not isinstance(name, str) or not _INPUT.fullmatch(name) or _BAD_INPUT.search(name) \
            or name.lower() in _FIXED_INPUTS:
        raise OpError(f"the setting {str(name)[:40]!r} is not allowed")


def _amount(name: str):
    if _HEAVY.search(name):
        return _number(0, 200)
    return _number(-50, 50) if _SIZES.search(name) else _number(-MAX_NUMBER, MAX_NUMBER)


def _input_value(name: str, v) -> None:
    if isinstance(v, str):
        if name == "StyledText":
            _text(300, lines=True)(v)
        elif name not in _CHOICE_INPUTS or not _CHOICE.fullmatch(v):
            raise OpError(f"{name} can't be set to that text")
    elif isinstance(v, list):
        if len(v) != 2:
            raise OpError(f"{name} needs two numbers for a position")
        for x in v:
            _number(-10, 10)(x)
    else:
        _amount(name)(v)


def _keys(name: str, v) -> None:
    if not isinstance(v, list) or not 1 <= len(v) <= 100:
        raise OpError(f"{name} needs 1 to 100 keys")
    for key in v:
        if not isinstance(key, list) or len(key) != 2:
            raise OpError(f"each key of {name} is [seconds, value]")
        _number(0, 60)(key[0])
        _amount(name)(key[1])


def check(op) -> None:
    """Raises OpError unless the op obeys every rule."""
    if not isinstance(op, dict):
        raise OpError("not an op")
    try:
        if len(json.dumps(op, allow_nan=False)) > MAX_JSON:
            raise OpError(f"longer than {MAX_JSON} characters")
    except (TypeError, ValueError, RecursionError) as e:
        raise e if isinstance(e, OpError) else OpError("not plain data") from None
    kind = op.get("do")
    if not isinstance(kind, str) or kind not in FIELDS:
        raise OpError("unknown kind of op")
    extra = set(op) - FIELDS[kind]
    if extra:
        raise OpError(f"unknown field {sorted(extra)[0][:40]!r}")
    if "shot" in FIELDS[kind] and not (isinstance(op.get("shot"), str) and 0 < len(op["shot"]) <= 64):
        raise OpError("shot is missing")
    if kind == "fusion":
        if not isinstance(op.get("tool"), str) or op["tool"] not in ALLOWLIST["fusionTools"]:
            raise OpError(f"the Fusion tool {str(op.get('tool'))[:60]!r} is not allowed")
        for part, one in (("inputs", _input_value), ("keys", _keys)):
            values = op.get(part, {})
            if not isinstance(values, dict):
                raise OpError(f"{part} must be named values")
            for name, v in values.items():
                _input_name(name)
                one(name, v)
        return
    call, args = op.get("call"), op.get("args")
    if not isinstance(call, str) or call not in ALLOWLIST[kind] or call not in METHODS[kind]:
        raise OpError(f"{kind} {str(call)[:60]!r} is not allowed")
    if not isinstance(args, list) or len(args) > MAX_ARGS:
        raise OpError(f"args must be a list of at most {MAX_ARGS}")
    METHODS[kind][call](args)


def problems(ops, shots: set[str] | None = None) -> list[str]:
    """Everything wrong with a list of ops. With `shots`, an op must name one of them (or "all")."""
    if not isinstance(ops, list):
        return ["ops must be a list"]
    out = [f"at most {MAX_OPS} ops are allowed, there are {len(ops)}"] if len(ops) > MAX_OPS else []
    for i, op in enumerate(ops[:MAX_OPS]):
        try:
            check(op)
            if shots is not None and "shot" in FIELDS[op["do"]] and op["shot"] not in shots | {"all"}:
                raise OpError(f"there is no shot {op['shot']!r}")
        except OpError as e:
            out.append(f"op {i}: {e}")
    return out


def clean(ops) -> list[dict]:
    """The ops that obey the rules. For saved ops, in case the rules became stricter since."""
    out = []
    for op in ops if isinstance(ops, list) else []:
        try:
            check(op)
            out.append(op)
        except OpError:
            pass
    return out[:MAX_OPS]
