"""AI edit planner: Claude Fable 5.2 on Amazon Bedrock picks the shots; code does the rest.

The model sees the transcript (with word timings) and sampled frames of every clip, in the order the
user filmed them, and returns shot choices. Everything it returns is re-validated by edl.normalize.
A deterministic fallback planner is used if the model call fails, so a video is always produced.
"""
from __future__ import annotations

import base64
import json
import logging
import re

from . import common as c
from .common import new_id
from .edl import MAX_SEGMENT, build_captions, empty, normalize

log = logging.getLogger(__name__)

STYLE_GUIDE = """You are the editor of a short-form vertical video (YouTube Shorts, Reels, TikTok).
The creator filmed the scenes in chronological order. Your job is to cut them into the most gripping
possible short while keeping the story and its meaning intact.

House style (matches the creator's reference video):
- Every shot is between 0.6 and 2.0 seconds. Average about 1.7 s. Never longer than 2.0 s.
- Open with the strongest hook in the first 2 seconds (a bold claim, a surprising visual, the payoff).
- Keep every sentence that carries the point. Cut filler words, false starts, repeats, silences and
  "um"s. A sentence may span several shots; cut on word boundaries, never mid-word.
- When the speaker names a thing, cut to the clip that shows that thing (B-roll) while the voice
  continues, if such a clip exists. Use the frames to judge which clip shows what.
- Keep chronological order unless moving a shot clearly improves the hook.
- Zoom: most shots get a slow push-in (from 1.0 to 1.06..1.12). On a key word or punchline use a
  punch-in (from 1.0 to 1.25..1.35). Put the zoom focus (x, y from 0 to 1) on the face or the object.
- Sound: "whoosh" on shots that start a new idea or scene (it peaks exactly on the cut), "pop" on
  punch-ins, "riser" at most once, right before the payoff. Most shots should have no effect.
- Emphasis: list the key words (nouns, numbers, product names, the one word that carries each phrase)
  that should appear big on screen. Roughly one in four spoken words.
- captionPosition: "lower" by default, "upper" if the lower third shows the important object,
  "middle" for talking-head close-ups.

Return ONLY a JSON object, no prose:
{"segments":[{"clipId":"...","in":0.0,"out":1.6,"zoom":{"from":1.0,"to":1.08,"x":0.5,"y":0.4},
"sfx":null,"captionPosition":"lower","why":"few words"}],"emphasis":["word"],"hook":"one sentence",
"caption":"post caption: one curiosity-driven line in the creator's language, then 3 to 5 relevant hashtags"}
Times are seconds in the source clip."""

STOP = set("""a an the and or but if so to of in on at for with from by is are was were be been it its
this that these those i you he she we they me my your our their as not no do does did have has had just
really very like um uh yeah okay ok""".split())


def _words_text(words: list[dict]) -> str:
    return " ".join(f"{w['text']}[{w['start']:.2f}-{w['end']:.2f}]" for w in words)


def _client():
    from anthropic import AnthropicBedrock
    return AnthropicBedrock(aws_region=c.BEDROCK_REGION)


def ask_model(clips: list[dict], words_by_clip: dict[str, list[dict]],
              frames: dict[str, list[tuple[float, bytes]]], insights: str = "") -> dict:
    content: list[dict] = []
    for i, cl in enumerate(clips, 1):
        content.append({"type": "text", "text": (
            f"CLIP {i} of {len(clips)}: clipId={cl['id']} duration={cl['duration']:.2f}s\n"
            f"Transcript (word[start-end]): {_words_text(words_by_clip.get(cl['id'], [])) or '(no speech)'}")})
        for t, jpg in frames.get(cl["id"], []):
            content.append({"type": "text", "text": f"frame of {cl['id']} at {t:.1f}s:"})
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpg).decode()}})
    task = "Plan the edit now."
    if insights:
        task += f"\nWhat worked on this creator's best-performing videos (follow it):\n{insights}"
    content.append({"type": "text", "text": task})

    with _client().messages.stream(
        model=c.MODEL_ID,
        max_tokens=32000,
        system=STYLE_GUIDE,
        output_config={"effort": "high"},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        msg = stream.get_final_message()
    if msg.stop_reason == "refusal":
        raise RuntimeError("model declined the request")
    text = "".join(b.text for b in msg.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("model returned no JSON")
    return json.loads(m.group(0))


def fallback_plan(clips: list[dict], words_by_clip: dict[str, list[dict]]) -> dict:
    """Simple rule-based cut: speech regions chopped into <= 1.8 s shots, B-roll trimmed."""
    segments, emphasis = [], set()
    for ci, cl in enumerate(clips):
        dur = cl["duration"] or 0
        words = words_by_clip.get(cl["id"], [])
        if words:
            start, prev_end = words[0]["start"], words[0]["start"]
            spans = []
            for w in words:
                if w["end"] - start > 1.8 or w["start"] - prev_end > 0.5:
                    spans.append((start, prev_end))
                    start = w["start"]
                prev_end = w["end"]
                clean = re.sub(r"[^\w]", "", w["text"]).lower()
                if len(clean) >= 6 and clean not in STOP:
                    emphasis.add(clean)
            spans.append((start, prev_end))
        else:
            n = 1 if dur < 3 else 2
            spans = [(dur * (k + 1) / (n + 1) - 0.8, dur * (k + 1) / (n + 1) + 0.8) for k in range(n)]
        for si, (a, b) in enumerate(spans):
            a, b = max(0.0, a - 0.05), min(dur or b + 0.1, b + 0.1)
            if b - a < 0.4:
                continue
            punch = len(segments) % 4 == 3
            segments.append({
                "clipId": cl["id"], "in": a, "out": min(b, a + MAX_SEGMENT),
                "zoom": {"from": 1.0, "to": 1.28 if punch else 1.08, "x": 0.5, "y": 0.42},
                "sfx": "whoosh" if si == 0 and ci > 0 else ("pop" if punch else None),
            })
    return {"segments": segments, "emphasis": sorted(emphasis)}


def plan(clips: list[dict], words_by_clip: dict[str, list[dict]],
         frames: dict[str, list[tuple[float, bytes]]], insights: str = "") -> tuple[dict, str, str]:
    """Returns (normalized EDL, source, suggested caption); source is "ai" or "fallback"."""
    durations = {cl["id"]: cl["duration"] for cl in clips}

    def _with_ids(raw: dict) -> dict:
        for s in raw.get("segments", []):
            s["id"] = new_id()
        return raw

    try:
        raw, source = _with_ids(ask_model(clips, words_by_clip, frames, insights)), "ai"
        edl = normalize({**empty(), "segments": raw.get("segments", [])}, durations)
    except Exception:  # noqa: BLE001 - never leave the user without a video
        log.exception("AI planning failed, using fallback planner")
        raw, source = _with_ids(fallback_plan(clips, words_by_clip)), "fallback"
        edl = normalize({**empty(), "segments": raw["segments"]}, durations)
    emphasis = {re.sub(r"[^\w'-]", "", str(w)).lower() for w in raw.get("emphasis", [])}
    positions = {s["id"]: s["captionPosition"] for s in raw.get("segments", [])
                 if s.get("captionPosition") in ("upper", "middle", "lower")}
    all_words = [w for cl in clips for w in words_by_clip.get(cl["id"], [])]
    edl["captions"] = build_captions(edl["segments"], all_words, emphasis, positions)
    caption = str(raw.get("caption") or "").strip()[:2000]
    if not caption:
        first = " ".join(w["text"] for w in all_words[:14]).strip()
        caption = (first + (" ..." if len(all_words) > 14 else "")) if first else ""
    return edl, source, caption
