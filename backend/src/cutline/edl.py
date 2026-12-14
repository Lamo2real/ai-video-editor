"""Edit decision list (EDL): validation, timeline math and caption timing.

All timing rules live here so the AI planner, the manual editor and the renderer agree.
"""
from __future__ import annotations

import re

from .common import MAX_SEGMENT, new_id

MIN_SEGMENT = 0.3
SFX = {"whoosh", "pop", "riser"}
POSITIONS = {"upper", "middle", "lower"}
MAX_WORDS_PER_CAPTION = 4


class EdlError(ValueError):
    pass


def _num(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def empty() -> dict:
    return {"version": 1, "width": 1080, "height": 1920, "fps": 30, "segments": [], "captions": [],
            "audio": {"originalGain": 1.0, "voiceoverGain": 1.0, "sfxGain": 0.7}}


def normalize(edl: dict, clip_durations: dict[str, float | None]) -> dict:
    """Return a clean copy that obeys every rule in docs/API.md. Raises EdlError if unusable."""
    if not isinstance(edl, dict) or not isinstance(edl.get("segments"), list):
        raise EdlError("The edit is missing its list of shots.")
    out = empty()
    seen = set()
    for s in edl["segments"]:
        clip_id = s.get("clipId")
        if clip_id not in clip_durations:
            continue
        dur = clip_durations[clip_id]
        start = max(0.0, _num(s.get("in")))
        end = _num(s.get("out"), start + MAX_SEGMENT)
        if dur:
            start = min(start, max(0.0, dur - MIN_SEGMENT))
            end = min(end, dur)
        end = min(end, start + MAX_SEGMENT)
        if end - start < MIN_SEGMENT - 1e-6:
            continue
        z = s.get("zoom") or {}
        zf = _clamp(_num(z.get("from"), 1.0), 1.0, 1.4)
        zt = _clamp(_num(z.get("to"), zf), 1.0, 1.4)
        sid = str(s.get("id") or new_id())
        if sid in seen:
            sid = new_id()
        seen.add(sid)
        sfx = s.get("sfx")
        out["segments"].append({
            "id": sid, "clipId": clip_id, "in": round(start, 3), "out": round(end, 3),
            "zoom": {"from": zf, "to": zt, "x": _clamp(_num(z.get("x"), 0.5), 0, 1),
                     "y": _clamp(_num(z.get("y"), 0.45), 0, 1)},
            "sfx": sfx if sfx in SFX else None,
        })
    if not out["segments"]:
        raise EdlError("The edit has no usable shots.")
    a = edl.get("audio") or {}
    out["audio"] = {k: round(_clamp(_num(a.get(k), out["audio"][k]), 0.0, 2.0), 3) for k in out["audio"]}
    out["captions"] = [_clean_caption(cap) for cap in edl.get("captions") or [] if cap.get("words")]
    out["captions"] = retime_captions(out["segments"], out["captions"])
    return out


def _clean_caption(cap: dict) -> dict:
    words = []
    for w in cap.get("words") or []:
        text = str(w.get("text", "")).strip()[:40]
        if not text:
            continue
        cw = {"text": text, "start": _num(w.get("start")), "end": _num(w.get("end")),
              "emphasis": bool(w.get("emphasis"))}
        if w.get("clipId") is not None and w.get("srcStart") is not None:
            cw.update(clipId=w["clipId"], srcStart=_num(w["srcStart"]),
                      srcEnd=_num(w.get("srcEnd"), _num(w["srcStart"]) + 0.3))
        words.append(cw)
    pos = cap.get("position")
    return {"start": _num(cap.get("start")), "end": _num(cap.get("end")),
            "position": pos if pos in POSITIONS else "lower", "words": words}


def timeline(segments: list[dict]) -> list[tuple[dict, float]]:
    """Pairs of (segment, start time on the output timeline)."""
    t, out = 0.0, []
    for s in segments:
        out.append((s, t))
        t += s["out"] - s["in"]
    return out


def total_duration(segments: list[dict]) -> float:
    return round(sum(s["out"] - s["in"] for s in segments), 3)


def map_source_time(segments: list[dict], clip_id: str, src: float) -> tuple[float, float] | None:
    """Output time of a source moment, plus the end of the segment it falls in."""
    for s, t0 in timeline(segments):
        if s["clipId"] == clip_id and s["in"] - 1e-3 <= src < s["out"]:
            return t0 + (src - s["in"]), t0 + (s["out"] - s["in"])
    return None


def retime_captions(segments: list[dict], captions: list[dict]) -> list[dict]:
    """Re-time words that know their source moment; drop words that were cut out."""
    out = []
    for cap in captions:
        words = []
        for w in cap["words"]:
            if "clipId" in w:
                m = map_source_time(segments, w["clipId"], w["srcStart"])
                if not m:
                    continue
                start, seg_end = m
                end = min(seg_end, start + max(0.08, w["srcEnd"] - w["srcStart"]))
                w = {**w, "start": round(start, 3), "end": round(end, 3)}
            words.append(w)
        if words:
            words.sort(key=lambda w: w["start"])
            out.append({**cap, "words": words, "start": words[0]["start"],
                        "end": max(w["end"] for w in words)})
    out.sort(key=lambda c: c["start"])
    total = total_duration(segments)
    # A caption stays up until the next one starts (or a short hold after its last word).
    for i, cap in enumerate(out):
        nxt = out[i + 1]["start"] if i + 1 < len(out) else total
        cap["end"] = round(min(nxt, max(cap["end"] + 0.35, cap["end"]), total), 3)
        cap["start"] = round(min(cap["start"], cap["end"]), 3)
    return [c for c in out if c["end"] > c["start"]]


_BREAK = re.compile(r"[.,!?;:]$")


def build_captions(segments: list[dict], words: list[dict], emphasis: set[str],
                   positions: dict[str, str] | None = None) -> list[dict]:
    """Group transcript words that survive the edit into short phrases (house style).

    words: [{text, start, end, clipId}] in source time.  emphasis: lowercase words to render big.
    positions: optional segment id -> caption position.
    """
    positions = positions or {}
    seg_of = {}
    placed = []
    for w in words:
        for s, t0 in timeline(segments):
            if s["clipId"] == w["clipId"] and s["in"] - 1e-3 <= w["start"] < s["out"]:
                start = t0 + w["start"] - s["in"]
                placed.append((start, w, s["id"]))
                seg_of[id(w)] = s["id"]
                break
    placed.sort(key=lambda x: x[0])
    caps, cur, last_end = [], [], None
    for start, w, sid in placed:
        clean = re.sub(r"[^\w'-]", "", w["text"]).lower()
        word = {"text": w["text"], "start": round(start, 3), "end": round(start + (w["end"] - w["start"]), 3),
                "emphasis": clean in emphasis, "clipId": w["clipId"], "srcStart": w["start"], "srcEnd": w["end"]}
        gap = last_end is not None and start - last_end > 0.35
        if cur and (len(cur) >= MAX_WORDS_PER_CAPTION or gap or _BREAK.search(cur[-1][0]["text"])):
            caps.append(cur)
            cur = []
        cur.append((word, sid))
        last_end = word["end"]
    if cur:
        caps.append(cur)
    captions = [{"start": g[0][0]["start"], "end": g[-1][0]["end"],
                 "position": positions.get(g[0][1], "lower"), "words": [w for w, _ in g]} for g in caps]
    return retime_captions(segments, captions)
