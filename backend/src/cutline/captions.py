"""Burned-in captions as an ASS subtitle file (rendered by libass).

House style: one short phrase at a time, revealed word by word. Runs of key words sit on their own
big ExtraBold line; the other words sit on small Bold lines above or below them. All caps.
"""
from __future__ import annotations

W, H = 1080, 1920
SMALL = 48
BIG_MAX = 140
CENTER_Y = {"upper": 520, "middle": 960, "lower": 1290}

HEADER = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat,{SMALL},&H00FFFFFF,&H00FFFFFF,&H64000000,&H8C000000,-1,0,0,0,100,100,0,0,1,1.2,3,5,60,60,0,1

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
    # Montserrat ExtraBold caps (spaces included) average ~0.62 em; keep big lines inside ~1000 px.
    return max(64, min(BIG_MAX, int(1000 / (0.62 * max(1, len(line))))))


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
            parts.append(r"{\fnMontserrat\fs%d\bord1.2\shad3}%s" % (SMALL, text))
    return r"\N".join(parts)


def build_ass(captions: list[dict]) -> str:
    events = []
    for cap in captions:
        words = cap["words"]
        y = CENTER_Y.get(cap.get("position"), CENTER_Y["lower"])
        for i, w in enumerate(words):
            start = w["start"] if i else cap["start"]
            end = words[i + 1]["start"] if i + 1 < len(words) else cap["end"]
            if end <= start:
                continue
            text = r"{\an5\pos(%d,%d)}" % (W // 2, y) + _render_text(words[: i + 1])
            events.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Cap,,0,0,0,,{text}")
    return HEADER + "\n".join(events) + "\n"
