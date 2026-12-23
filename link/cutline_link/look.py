"""The look of a Cutline video as plain numbers: framing, zoom, joins, captions. No Resolve here.

Frames are counted from the first frame of the shot. Positions are fractions of the 1080x1920 picture,
y from the top, like in the edit; fusion.py turns y around for Fusion.
"""
from __future__ import annotations

W, H, FPS = 1080, 1920, 30

PUNCH = 0.15    # zoom changes bigger than this are punch-ins; smaller ones are drifts
JOIN = 4        # a join touches the last 4 frames of one shot and the first 4 of the next
JOIN_ZOOM = 0.4
WHIP_LENGTH = 0.15  # Fusion's DirectionalBlur length is a fraction of the picture width

# Captions. Sizes are the pixel sizes of the house style, measured the way subtitle renderers do:
# from the top to the bottom of the font's tallest letters. Montserrat is 1.562 em tall that way.
SMALL, BIG_MAX = 48, 140
FONT_HEIGHT = 1.562
SAFE_X = (0.12, 0.88)
SAFE_Y = (0.12, 0.80)
SAFE_WIDTH = (SAFE_X[1] - SAFE_X[0]) * W
CAPS_EM = 0.62
CAPTION_Y = {"middle": 0.548, "upper": 0.17, "lower": 0.64}


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def frame_of(seconds: float) -> int:
    return int(seconds * FPS + 0.5)


def speed_of(seg: dict) -> float:
    return max(1.0, float(seg.get("speed") or 1))


def on_screen(seg: dict) -> float:
    return (seg["out"] - seg["in"]) / speed_of(seg)


def shot_ends(segments: list[dict]) -> list[int]:
    """The frame where each shot should end. Rounded from the running total in seconds, so 40 shots of
    1.71 s end where the captions and voice expect, instead of 40 rounding errors later."""
    ends, total = [], 0.0
    for seg in segments:
        total += on_screen(seg)
        ends.append(max(frame_of(total), (ends[-1] if ends else 0) + 1))
    return ends


# --- picture -------------------------------------------------------------------------------------

def _join_frames(frames: int) -> int:
    return min(JOIN, max(1, frames // 3))


def zoom_values(frames: int, z_from: float, z_to: float, head: str = "cut", tail: str = "cut") -> list[float]:
    """Punch-ins ease out so they land fast and settle; drifts ease in and out so they glide.
    A "zoom" join rushes into the end of one shot and lands the next one from close up."""
    k = _join_frames(frames)
    out = []
    for n in range(frames):
        t = n / max(1, frames - 1)
        curve = 1 - (1 - t) ** 3 if abs(z_to - z_from) > PUNCH else t * t * (3 - 2 * t)
        z = z_from + (z_to - z_from) * curve
        if tail == "zoom" and n >= frames - k:
            z += ((n - (frames - k) + 1) / k) ** 2 * JOIN_ZOOM
        if head == "zoom" and n < k:
            z += (1 - n / k) ** 2 * JOIN_ZOOM
        out.append(z)
    return out


def whip_values(frames: int, head: str, tail: str) -> list[float]:
    """Hard sideways motion blur across the cut."""
    k = _join_frames(frames)
    return [WHIP_LENGTH if (head == "whip" and n < k) or (tail == "whip" and n >= frames - k) else 0.0
            for n in range(frames)]


def dip_values(frames: int, head: str, tail: str) -> list[float]:
    """Brightness for a quick fade through black."""
    k = _join_frames(frames)
    out = []
    for n in range(frames):
        v = 1.0
        if head == "dip" and n < k:
            v = n / k
        if tail == "dip" and n >= frames - k:
            v = min(v, 1 - (n - (frames - k)) / k)
        out.append(v)
    return out


def crop_x(seg: dict) -> float:
    try:
        return clamp(float(seg.get("cropX", 0.5)), 0.0, 1.0)
    except (TypeError, ValueError):
        return 0.5


def cover(width: int, height: int, crop: float) -> tuple[float, float]:
    """(size, centre x) that make a clip fill the frame, with the 9:16 window at `crop` across it."""
    size = max(W / width, H / height)
    shown = width * size
    return size, (shown / 2 - (shown - W) * crop) / W


def zoom_pivot(width: int, height: int, crop: float, x: float, y: float) -> tuple[float, float]:
    """The zoom's still point, from the 9:16 window to the whole clip. The zoom runs on the clip before it
    is fitted, so a 4K clip stays sharp."""
    size = max(W / width, H / height)
    across, down = W / (width * size), H / (height * size)
    return (1 - across) * crop + across * x, (1 - down) / 2 + down * y


# --- captions ------------------------------------------------------------------------------------

def _size(text: str, low: int, high: int) -> int:
    return max(low, min(high, int(SAFE_WIDTH / (CAPS_EM * max(1, len(text))))))


def caption_lines(cap: dict) -> list[dict]:
    """Runs of key words get their own big line; the other words sit on small lines above or below.
    Each line: text, big, px, y (its centre), and steps: (frame on the video, share of the line shown)."""
    lines: list[dict] = []
    for i, word in enumerate(cap["words"]):
        big = bool(word.get("emphasis"))
        text = " ".join(str(word["text"]).split()).upper()
        if not text:
            continue
        at = frame_of(word["start"] if i else cap["start"])
        if not lines or lines[-1]["big"] != big:
            lines.append({"big": big, "text": text, "shown": [(at, len(text))]})
        else:
            line = lines[-1]
            line["text"] += " " + text
            line["shown"].append((at, len(line["text"])))
    for line in lines:
        n = len(line["text"])
        line["px"] = _size(line["text"], 56, BIG_MAX) if line["big"] else _size(line["text"], 30, SMALL)
        # Half a letter further than the word's end, so rounding can't cut its last letter off. The
        # letter after it is a space.
        line["steps"] = [(at, 1.0 if count == n else (count + 0.5) / n) for at, count in line.pop("shown")]
    # The block is placed for the full phrase, so nothing jumps as words appear.
    half = sum(x["px"] * (1.1 if x["big"] else 1.25) for x in lines) / H / 2
    centre = CAPTION_Y.get(cap.get("position"), CAPTION_Y["middle"])
    centre = min(max(centre, SAFE_Y[0] + half), max(SAFE_Y[0] + half, SAFE_Y[1] - half))
    y = centre - sum(x["px"] for x in lines) / H / 2
    for line in lines:
        line["y"] = y + line["px"] / H / 2
        y += line["px"] / H
    return lines


def text_size(px: float) -> float:
    """Text+ measures letters in em, as a fraction of the picture width."""
    return px / FONT_HEIGHT / W


def shot_captions(captions: list[dict], start: int, frames: int) -> list[dict]:
    """The caption lines seen during one shot, with `shown`: the share of the line shown at each of the
    shot's frames. A caption that runs over a cut appears in both shots, each with its own part."""
    out = []
    for cap in captions:
        end = frame_of(cap["end"])
        if end <= start or frame_of(cap["start"]) >= start + frames:
            continue
        for line in caption_lines(cap):
            shown = []
            for f in range(start, start + frames):
                share = 0.0
                if f < end:
                    for at, s in line["steps"]:
                        if at <= f:
                            share = s
                shown.append(share)
            if any(shown):
                out.append({**line, "shown": shown})
    return out


# --- ops -----------------------------------------------------------------------------------------

def key_values(keys: list, frames: int) -> list[float]:
    """[[seconds, value], ...] as one value per frame, in straight lines between the keys."""
    points = sorted((float(t) * FPS, float(v)) for t, v in keys)
    out = []
    for n in range(frames):
        if n <= points[0][0]:
            out.append(points[0][1])
            continue
        for (a, va), (b, vb) in zip(points, points[1:]):
            if a <= n <= b:
                out.append(vb if b == a else va + (vb - va) * (n - a) / (b - a))
                break
        else:
            out.append(points[-1][1])
    return out
