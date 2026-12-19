"""Point the vertical frame at the action: the main subject centred, a key object always in view.

The model reports, per shot, where things are in the source frame it was shown (fractions, x from
the left, y from the top):
- "subject": the person or thing the shot is about (the player on the ball, the speaker), and
- "keep": what must never leave the frame (the ball, the product), as a point or a box covering where
  it moves during the shot.

Code then turns that into two numbers the renderer understands:
- cropX: where the 9:16 window sits across a wider source (0 = left edge, 1 = right edge), and
- the zoom focus x/y, plus less zoom when the shot is zoomed in too far to keep the object in view.

The window is fixed for the whole shot (at most 2 seconds), so "keep" works best as a box over the
object's path. The object wins over centring: the subject is as central as the object allows.
"""
from __future__ import annotations

from . import layout

OUT_ASPECT = 9 / 16
MARGIN = 0.06  # keep the object this far inside the visible edge (fraction of the visible width)


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _point(v) -> tuple[float, float] | None:
    if not isinstance(v, dict):
        return None
    try:
        x, y = float(v["x"]), float(v["y"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= x <= 1 and 0 <= y <= 1):
        return None
    return x, y


def _box(v) -> tuple[float, float, float, float] | None:
    """(x0, y0, x1, y1) from {"x","y"} with optional "w","h" (centre and size)."""
    p = _point(v)
    if not p:
        return None
    w = _clamp(float(v.get("w") or 0), 0, 1)
    h = _clamp(float(v.get("h") or 0), 0, 1)
    return (_clamp(p[0] - w / 2, 0, 1), _clamp(p[1] - h / 2, 0, 1),
            _clamp(p[0] + w / 2, 0, 1), _clamp(p[1] + h / 2, 0, 1))


def visible_width(aspect: float | None) -> float:
    """Share of the source width the 9:16 window shows (1 for sources that are 9:16 or taller)."""
    if not aspect or aspect <= OUT_ASPECT:
        return 1.0
    return OUT_ASPECT / aspect


def visible_height(aspect: float | None) -> float:
    if not aspect or aspect >= OUT_ASPECT:
        return 1.0
    return aspect / OUT_ASPECT


def _slide(target_lo: float, size: float, keep: tuple[float, float] | None, margin: float) -> float:
    """Left (or top) edge of a window of `size` on 0..1: as close to target_lo as keeping `keep` inside allows."""
    lo = _clamp(target_lo, 0.0, 1.0 - size)
    if keep:
        k0, k1 = keep
        need_lo, need_hi = k1 + margin - size, k0 - margin  # window start must lie in [need_lo, need_hi]
        if need_lo <= need_hi:
            lo = _clamp(lo, need_lo, need_hi)
        else:  # the object is wider than the window: centre on it
            lo = (k0 + k1) / 2 - size / 2
        lo = _clamp(lo, 0.0, 1.0 - size)
    return lo


def _fits(win_lo: float, size: float, keep: tuple[float, float], margin: float) -> bool:
    return win_lo + margin * 0.5 <= keep[0] and keep[1] <= win_lo + size - margin * 0.5


def frame_shot(zoom: dict, aspect: float | None, subject=None, keep=None, eyes=None) -> tuple[float, dict]:
    """Returns (cropX, zoom) for one shot. Unknown positions leave that part as it was."""
    subj, box = _point(subject), _box(keep)
    vw, vh = visible_width(aspect), visible_height(aspect)

    # 1. Across a wide source: slide the 9:16 window to the subject, never losing the object.
    crop_x = 0.5
    win_x0 = (1 - vw) / 2
    if vw < 1 and (subj or box):
        target = (subj[0] if subj else (box[0] + box[2]) / 2) - vw / 2
        win_x0 = _slide(target, vw, (box[0], box[2]) if box else None, MARGIN * vw)
        crop_x = round(win_x0 / (1 - vw), 3)
    win_y0 = (1 - vh) / 2

    def to_window(x: float, y: float) -> tuple[float, float]:
        return (_clamp((x - win_x0) / vw, 0, 1), _clamp((y - win_y0) / vh, 0, 1))

    # 2. Eyes on the upper third (layout rule), in window coordinates.
    if eyes is not None and isinstance(eyes, (int, float)):
        zoom = layout.frame_for_eyes(zoom, _clamp((float(eyes) - win_y0) / vh, 0, 1))

    # 3. Inside the window: zoom focus on the subject, and enough room that the object stays in view.
    if not (subj or box):
        return crop_x, zoom
    s = to_window(*subj) if subj else None
    k = None
    if box:
        a, b = to_window(box[0], box[1]), to_window(box[2], box[3])
        k = (a[0], a[1], b[0], b[1])
    zf, zt = zoom["from"], zoom["to"]
    x, y = zoom["x"], zoom["y"]
    for _ in range(40):
        zm = max(zf, zt)
        size = 1 / zm
        if zm <= 1.001:
            break
        tx = (s[0] if s else (k[0] + k[2]) / 2) - size / 2
        lo_x = _slide(tx, size, (k[0], k[2]) if k else None, MARGIN * size)
        if eyes is None:
            ty = (s[1] if s else (k[1] + k[3]) / 2) - size / 2
            lo_y = _slide(ty, size, (k[1], k[3]) if k else None, MARGIN * size)
        else:  # the eye framing owns y; only check the object still fits
            lo_y = (1 - size) * y
        ok = not k or (_fits(lo_x, size, (k[0], k[2]), MARGIN * size)
                       and _fits(lo_y, size, (k[1], k[3]), MARGIN * size))
        if ok:
            x = lo_x / (1 - size)
            if eyes is None:
                y = lo_y / (1 - size)
            break
        # Too tight to keep the object in view: zoom out a little and try again.
        zf, zt = max(1.0, zf - 0.02), max(1.0, zt - 0.02)
    return crop_x, {**zoom, "from": round(zf, 3), "to": round(zt, 3),
                    "x": round(_clamp(x, 0, 1), 3), "y": round(_clamp(y, 0, 1), 3)}
