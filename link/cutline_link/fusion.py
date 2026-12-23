"""Builds one shot's Fusion composition:

MediaIn > zoom > fit on a 1080x1920 background > whip blur > grade and dip > `fusion` ops > captions > MediaOut

Two rules learned from other people's measurements on real installs:
- Never hold comp.Lock() while setting values: they read back fine, but the render ignores them.
- MediaOut must lead back to MediaIn, or the render skips the composition or fails.
"""
from __future__ import annotations

from . import look
from .errors import LinkError

BROKEN = "DaVinci Resolve could not build the effects of a shot. Restart Resolve, then try again."
FALLBACK_FONT = ("Open Sans", "Bold")  # comes with Resolve


def pick_fonts(installed) -> dict:
    """{big: (font, style)}. `installed` is Fusion's {font: {style: file}}, or None when it won't say."""
    want = {True: [("Montserrat", "ExtraBold"), ("Montserrat ExtraBold", "Regular"), ("Montserrat", "Bold")],
            False: [("Montserrat", "Bold")]}
    if not isinstance(installed, dict) or not installed:
        return {big: names[0] for big, names in want.items()}
    return {big: next((x for x in names if x[1] in (installed.get(x[0]) or {})), FALLBACK_FONT)
            for big, names in want.items()}


def installed_fonts(resolve):
    try:
        return resolve.Fusion().FontManager.GetFontList()
    except Exception:  # only used to choose a font; captions work without it
        return None


def _is_connected(tool, name: str) -> bool:
    try:
        return getattr(tool, name).GetConnectedOutput() is not None
    except Exception:
        return False


class Composition:
    """A chain of tools. `last` is the picture so far; every step reads it and becomes the new `last`."""

    def __init__(self, comp, frames: int):
        self.comp, self.frames = comp, frames
        self.count = 0
        self.links = []
        self.media_in = self._existing("MediaIn")
        self.media_out = self._existing("MediaOut")
        self.last = self.media_in
        attrs = comp.GetAttrs() or {}
        first, last = attrs.get("COMPN_RenderStart"), attrs.get("COMPN_RenderEnd")
        self.first = float(first or 0)
        # Resolve should count this in timeline frames. If it counts the clip's own frames instead
        # (a 60 fps clip), stretch our keyframes over its range so the timing stays right.
        length = float(last) - self.first if last is not None else 0
        self.step = length / (frames - 1) if frames > 1 and length > 0 else 1.0
        if abs(self.step - 1) * frames < 1.5:
            self.step = 1.0

    def _existing(self, kind: str):
        tool = self.comp.FindTool(kind + "1")
        if tool is None:
            tool = next(iter((self.comp.GetToolList(False, kind) or {}).values()), None)
        if tool is None:
            raise LinkError(BROKEN)
        return tool

    def add(self, kind: str):
        """A new tool, or None when this Resolve doesn't have it."""
        try:
            self.comp.SetActiveTool(None)  # else Fusion may wire the new tool in by itself
        except Exception:
            pass
        self.count += 1
        return self.comp.AddTool(kind, self.count, 1)

    def need(self, kind: str):
        tool = self.add(kind)
        if tool is None:
            raise LinkError(BROKEN)
        return tool

    def connect(self, tool, names, source) -> bool:
        """`names`: what the input may be called, best guess first."""
        for name in names:
            if tool.ConnectInput(name, source) or _is_connected(tool, name):
                self.links.append((tool, name, source))
                return True
        return False

    def join(self, tool, name: str, source) -> None:
        if not self.connect(tool, [name], source):
            raise LinkError(BROKEN)

    def time(self, frame: int) -> float:
        return self.first + frame * self.step

    def animate(self, tool, name: str, values: list[float]) -> None:
        """A key on every frame: exact, and free of the overshoot curves add between far keys."""
        if max(values) - min(values) < 1e-6:
            tool.SetInput(name, values[0])
            return
        tool.AddModifier(name, "BezierSpline")
        for frame, value in enumerate(values):
            tool.SetInput(name, value, self.time(frame))
        # A fresh curve gets a key at the playhead, holding the old value. If that is outside the shot it
        # has to go; inside the shot it was just overwritten.
        now = getattr(self.comp, "CurrentTime", None)
        if isinstance(now, (int, float)) and not self.time(0) <= now <= self.time(self.frames - 1):
            try:
                getattr(tool, name).GetConnectedOutput().GetTool().DeleteKeyFrames(now)
            except Exception:
                pass  # it only bends the curve before the first frame

    def over(self, tool) -> None:
        """Lay a picture (text, a colour) over the chain."""
        merge = self.need("Merge")
        self.join(merge, "Background", self.last)
        self.join(merge, "Foreground", tool)
        self.last = merge

    def canvas(self, tool) -> None:
        tool.SetInput("UseFrameFormatSettings", 0)
        tool.SetInput("Width", look.W)
        tool.SetInput("Height", look.H)

    # --- the steps ---

    def frame_shot(self, seg: dict, size: tuple[int, int], head: str, tail: str) -> None:
        width, height = size
        crop, zoom = look.crop_x(seg), seg["zoom"]
        x, y = look.zoom_pivot(width, height, crop, zoom["x"], zoom["y"])
        move = self.need("Transform")
        self.join(move, "Input", self.media_in)
        move.SetInput("Pivot", {1: x, 2: 1 - y})
        self.animate(move, "Size", look.zoom_values(self.frames, zoom["from"], zoom["to"], head, tail))

        back = self.need("Background")
        self.canvas(back)
        fit = self.need("Merge")
        self.join(fit, "Background", back)
        self.join(fit, "Foreground", move)
        scale, centre = look.cover(width, height, crop)
        fit.SetInput("Size", scale)
        fit.SetInput("Center", {1: centre, 2: 0.5})
        self.last = fit

        if "whip" in (head, tail):
            blur = self.need("DirectionalBlur")
            self.join(blur, "Input", self.last)
            self.animate(blur, "Length", look.whip_values(self.frames, head, tail))
            self.last = blur

        grade = self.need("BrightnessContrast")
        self.join(grade, "Input", self.last)
        # One restrained look across every shot. "No contrast" is 0 in some Fusion tools and 1 in others.
        neutral = grade.GetInput("Contrast")
        grade.SetInput("Contrast", (neutral if isinstance(neutral, (int, float)) else 0) + 0.04)
        grade.SetInput("Saturation", 1.06)
        grade.SetInput("Gamma", 0.99)
        self.animate(grade, "Gain", look.dip_values(self.frames, head, tail))
        self.last = grade

    def captions(self, lines: list[dict], fonts: dict) -> None:
        for line in lines:
            text = self.need("TextPlus")
            self.canvas(text)
            font, style = fonts[line["big"]]
            text.SetInput("StyledText", line["text"].lstrip("=:") or " ")  # never an expression
            text.SetInput("Font", font)
            text.SetInput("Style", style)
            text.SetInput("Size", look.text_size(line["px"]))
            text.SetInput("Center", {1: 0.5, 2: 1 - line["y"]})
            text.SetInput("HorizontalJustificationNew", 3)  # centred
            text.SetInput("VerticalJustificationNew", 3)
            for colour in ("Red1", "Green1", "Blue1"):
                text.SetInput(colour, 1)
            text.SetInput("Enabled3", 1)  # Text+'s third layer is a black shadow
            text.SetInput("Opacity3", 0.6)
            self.animate(text, "End", line["shown"])  # Write On
            self.over(text)

    def finish(self) -> None:
        self.join(self.media_out, "Input", self.last)
        # Adding tools can rewire earlier ones, and a loose end fails the whole render.
        for tool, name, source in self.links:
            if not _is_connected(tool, name) and not tool.ConnectInput(name, source):
                raise LinkError(BROKEN)


def source_size(media_in, clip: dict, media) -> tuple[int, int]:
    """The clip's size as Fusion sees it: turned upright when it was filmed upright."""
    guesses = []
    try:
        attrs = media_in.GetAttrs() or {}
        guesses.append((attrs.get("TOOLI_ImageWidth"), attrs.get("TOOLI_ImageHeight")))
    except Exception:
        pass
    guesses.append((clip.get("width"), clip.get("height")))
    guesses.append(tuple(str(media.GetClipProperty("Resolution") or "").lower().split("x")))
    for guess in guesses:
        try:
            width, height = (int(float(v)) for v in guess)
        except (TypeError, ValueError):
            continue
        if width > 0 and height > 0:
            return width, height
    return look.W, look.H
