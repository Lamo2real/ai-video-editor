"""Where things go on a vertical (9:16) video, so nothing important hides under the platform's own UI.

These rules are always on. They come from a creator's guide to safe zones on TikTok, Reels and Shorts,
measured from its on-screen overlays. All numbers are fractions of the frame: x from the left, y from
the top (0 to 1).

1. Eyes on the upper third. The speaker's eyes sit near 34 percent from the top, not up near 22
   percent. That leaves room above the head for visuals, and the face reads first.
2. Text in the middle. Captions go in the band across the chest, about 51 to 59 percent from the top,
   never down at the bottom of the screen.
3. Images and objects in the two visual zones: above the head (12 to 22 percent) or just below the
   captions (60 to 77 percent), both in the centre (24 to 76 percent across).
4. Never put anything that matters where the app draws over the video:
   - the top strip (status bar, tabs): 0 to 11 percent,
   - the left and right edges: the outer 10 percent,
   - the right side from mid-height down (like, comment, share buttons): beyond 88 percent across,
   - the bottom (name, description, music, progress bar): from 83.5 percent down.
This simple layout gives every visual its own space on screen, so the video looks clean.
"""
from __future__ import annotations

# Measured zones (fractions of the frame).
EYE_LINE = 0.34
TOO_HIGH_EYES = 0.22
TEXT_BAND = (0.51, 0.585)
VISUAL_TOP = (0.12, 0.22)
VISUAL_LOWER = (0.60, 0.77)
VISUAL_X = (0.24, 0.76)
UI_TOP = 0.11
UI_SIDE = 0.10
UI_RIGHT_BUTTONS = 0.88  # x beyond this, from mid-height down
UI_BOTTOM = 0.835

# Where text may be drawn at all: inside the edges and the buttons, above the description.
SAFE_TEXT_X = (0.12, 0.88)
SAFE_TEXT_Y = (0.12, 0.80)

# Caption anchors (centre of the caption block). "middle" is the house default: the chest band.
CAPTION_Y = {
    "middle": round(sum(TEXT_BAND) / 2, 3),   # 0.548
    "upper": round(sum(VISUAL_TOP) / 2, 3),    # 0.17, above the head, when the chest shows the object
    "lower": 0.64,                             # just under the band, still well above the UI
}
DEFAULT_CAPTION = "middle"


def caption_center(position: str | None, block_height: float) -> float:
    """Centre y (fraction) for a caption block of this height, kept fully inside the safe text area."""
    y = CAPTION_Y.get(position or DEFAULT_CAPTION, CAPTION_Y[DEFAULT_CAPTION])
    half = block_height / 2
    top, bottom = SAFE_TEXT_Y
    return min(max(y, top + half), max(top + half, bottom - half))


def focus_for_eyes(eye_y: float, zoom: float, focus_y: float) -> float:
    """The zoom focus y that brings the eyes as close to the eye line as this zoom allows.

    With zoom z and focus f, a point at source height e shows at z*e - (z-1)*f. Solving for the eye
    line gives f; it is clamped to 0..1, so a gentle push-in can only nudge the framing a little.
    The amount of zoom is never changed for this."""
    if zoom <= 1.001:
        return focus_y
    f = (zoom * eye_y - EYE_LINE) / (zoom - 1)
    return round(min(1.0, max(0.0, f)), 3)


def eyes_on_screen(eye_y: float, zoom: float, focus_y: float) -> float:
    return zoom * eye_y - (zoom - 1) * focus_y


EYE_TOLERANCE = 0.03  # close enough to the line
BASE_ZOOM_MAX = 1.15  # the most we zoom in just to place the eyes (keeps the picture sharp)
ZOOM_MAX = 1.4


def frame_for_eyes(zoom: dict, eye_y: float | None) -> dict:
    """Reframe a shot so the eyes sit on the upper-third eye line from its first frame.

    If the eyes are too high or too low, the shot gets a small base zoom (at most BASE_ZOOM_MAX) and
    a focus that slides the eyes onto the line; the shot's own push-in or punch-in is kept on top."""
    if eye_y is None or not 0.0 < eye_y < 1.0:
        return zoom
    zf, zt, y = zoom["from"], zoom["to"], zoom["y"]
    if abs(eyes_on_screen(eye_y, zf, y) - EYE_LINE) <= EYE_TOLERANCE:
        return zoom
    # The zoom that puts the eyes on the line with the focus at the very top (eyes too high) or bottom.
    need = EYE_LINE / eye_y if eye_y < EYE_LINE else (1 - EYE_LINE) / (1 - eye_y)
    base = min(BASE_ZOOM_MAX, max(zf, need))
    lift = base - zf
    zf, zt = base, min(ZOOM_MAX, zt + lift)
    mid = (zf + zt) / 2
    return {**zoom, "from": round(zf, 3), "to": round(zt, 3), "y": focus_for_eyes(eye_y, mid, y)}


RULES = f"""Screen layout (ALWAYS follow; the platform's buttons and text cover parts of a vertical video)
All positions are fractions of the 9:16 frame: x from the left, y from the top.
- Eyes on the upper third: in every shot with a face, the eyes should end up near y={EYE_LINE}, never up
  near y={TOO_HIGH_EYES} or higher. Report where the eyes are in each shot as "eyes": y of the eyes in the
  frame you were shown (0 to 1), or null when no face is visible. Code frames the shot from it.
- Text in the middle: captions sit in the band across the chest, y {TEXT_BAND[0]} to {TEXT_BAND[1]}
  ("middle", the default). Never at the bottom of the screen.
- Objects and products in the visual zones: above the head (y {VISUAL_TOP[0]} to {VISUAL_TOP[1]}) or just
  under the captions (y {VISUAL_LOWER[0]} to {VISUAL_LOWER[1]}), horizontally in the centre (x {VISUAL_X[0]}
  to {VISUAL_X[1]}). Aim the zoom focus so the important thing lands there.
- Keep everything that matters out of the app's UI: the top strip (y below {UI_TOP}), the outer
  {int(UI_SIDE * 100)} percent on the left and right, the right side from mid-height down (x beyond
  {UI_RIGHT_BUTTONS}: like, comment and share buttons) and the bottom (y beyond {UI_BOTTOM}: name,
  description, music). Never frame a face, a product or a key action there.
- captionPosition: "middle" by default. "upper" (above the head) only when the chest area shows the
  important object. "lower" (y about 0.64) only when the face or object fills the middle."""
