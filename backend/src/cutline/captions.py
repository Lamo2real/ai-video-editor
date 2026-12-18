"""Burned-in captions as an ASS subtitle file (rendered by libass).

House style: one short phrase at a time, revealed word by word. Runs of key words sit on their own
big ExtraBold line; the other words sit on small Bold lines above or below them. All caps.
Placement follows layout.py: the chest band by default, always inside the safe text area, clear of
the platform's buttons on the right and its description at the bottom.
"""
from __future__ import annotations

from . import layout

W, H = 1080, 1920
SMALL = 48
BIG_MAX = 140
# Text may span the safe width only (about 820 px), so it never runs under the side buttons.
SAFE_WIDTH = (layout.SAFE_TEXT_X[1] - layout.SAFE_TEXT_X[0]) * W
MARGIN = round(layout.SAFE_TEXT_X[0] * W)  # a rare overlong line wraps inside these margins
CAPS_EM = 0.62  # Montserrat caps, spaces included, average advance per character in em

HEADER = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat,{SMALL},&H00FFFFFF,&H00FFFFFF,&H64000000,&H8C000000,-1,0,0,0,100,100,0,0,1,1.2,3,5,{MARGIN},{MARGIN},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _ts(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").upper()


def big_size(line: str) -> int:
    return max(56, min(BIG_MAX, int(SAFE_WIDTH / (CAPS_EM * max(1, len(line))))))


def small_size(line: str) -> int:
    return max(30, min(SMALL, int(SAFE_WIDTH / (CAPS_EM * max(1, len(line))))))


def block_height(words: list[dict]) -> float:
    """Height of the whole caption (all its words), as a fraction of the frame."""
    px = sum((big_size(t) * 1.1) if big else (small_size(t) * 1.25) for big, t in _lines(words))
    return px / H


def _lines(words: list[dict]) -> list[tuple[bool, str]]:
    lines: list[tuple[bool, str]] = []
    for w in words:
        big = bool(w.get("emphasis"))
        txt = _esc(w["text"])
        if lines and lines[-1][0] == big:
            lines[-1] = (big, lines[-1][1] + " " + txt)
        else:
            lines.append((big, txt))
    return lines


def _render_text(words: list[dict]) -> str:
    parts = []
    for big, text in _lines(words):
        if big:
            parts.append(r"{\fnMontserrat ExtraBold\fs%d\bord1.6\shad4}%s" % (big_size(text), text))
        else:
            parts.append(r"{\fnMontserrat\fs%d\bord1.2\shad3}%s" % (small_size(text), text))
    return r"\N".join(parts)


def build_ass(captions: list[dict]) -> str:
    events = []
    for cap in captions:
        words = cap["words"]
        # Sized for the full phrase, so it does not jump as words appear.
        y = round(layout.caption_center(cap.get("position"), block_height(words)) * H)
        for i, w in enumerate(words):
            start = w["start"] if i else cap["start"]
            end = words[i + 1]["start"] if i + 1 < len(words) else cap["end"]
            if end <= start:
                continue
            text = r"{\an5\pos(%d,%d)}" % (W // 2, y) + _render_text(words[: i + 1])
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{text}")
    return HEADER + "\n".join(events) + "\n"
