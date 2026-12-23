"""AI edit planner: the person's chosen model on Amazon Bedrock (Claude Opus 5.6 by default) picks the
shots; code does the rest, and DaVinci Resolve builds the video.

The model sees the transcript (with word timings) and sampled frames of every clip, in the order the
user filmed them, and returns shot choices. Everything it returns is re-validated by edl.normalize.
A deterministic fallback planner is used if the model call fails, so a video is always produced.
"""
from __future__ import annotations

import json
import logging
import re

from . import ai, framing, layout
from .common import new_id
from .edl import MAX_SEGMENT, build_captions, empty, normalize

log = logging.getLogger(__name__)

STYLE_GUIDE = """You are the editor of a short-form vertical video (YouTube Shorts, Reels, TikTok).
The creator filmed the scenes in chronological order. Cut them into the most gripping short you can
while keeping the story and its meaning intact. The finish should feel modern and elegant: confident
rhythm, restraint, every effect motivated by what is on screen.

The creator's brief and example video (when given, they come first in the material)
- The brief says what the video is and what to look for. Follow it closely: it outranks every style
  suggestion below. Only the 2.0 second shot limit and the screen layout rules can't be overridden.
- An example video is the look to copy. Match its measured pacing (shot lengths, cuts per second, kept
  within 0.6 to 2.0 s), and from its timeline image its framing (how close, how centred), how much it
  zooms, how shots join, its energy and its caption look, adapted to this footage.

Subject and action
- First work out what the footage is (a talk to camera, a sport, cooking, a product, a trip) and what
  its best moments are, using the brief, the transcript and the frames. Each clip comes with a timeline
  image: tiles left to right, top to bottom, at the times given. Use it to find where the action is.
- Build the edit from the peak moments. Start a shot just before the action begins and cut right after
  it lands. Leave out the waiting in between.
- Sports (for example football): the highlights are a player dribbling past defenders, a skill move, a
  pass that splits the defence, a shot, a goal, a save and the celebration. Show the build-up, the shot
  and the ball going in. For a goal you may use two shots of the same action (the strike, then the net).
- Follow the main subject (the player on the ball, the person speaking, the hands making something):
  report "subject" as its position in the source frame during the shot. It is centred for you.
- Report "keep" for anything that must never leave the frame during the shot, such as the ball or the
  product: its position, with "w" and "h" covering the area it moves through during the shot. The frame
  is placed so it stays in view, even if the subject can't be exactly centred then.
- Positions are fractions of the whole source frame (x from the left, y from the top). For a tile of
  a timeline image, use the same fractions of that tile.

Shot length (time ON SCREEN)
- Every shot is on screen between 0.6 and 2.0 seconds, never longer. Average about 1.6 s.
- Vary the rhythm: quick 0.6 to 1.0 s shots to build energy, 1.6 to 2.0 s shots to let a key line or
  a beautiful image breathe, especially right after a punchline. Never five equal lengths in a row.
- Open with the strongest hook in the first 2 seconds (a bold claim, a surprising visual, the payoff).

Where to cut
- Keep every sentence that carries the point. Cut filler, false starts, repeats, silences, "um"s.
  Cut on word boundaries, never mid-word; leave about 0.05 s of air before the first word.
- Cut on action: cut while something is moving (a hand reaching, a door opening, a turn of the head)
  and pick up the next shot mid-movement, so motion carries the eye across the cut.
- Cut before a movement finishes, not after it settles; trim dead frames where nothing changes.
- When the speaker names a thing, cut to the clip that shows it (B-roll) while the voice continues.
  Use the frames to judge what each clip shows and where the action happens inside it.
- Keep chronological order unless moving a shot clearly improves the hook.

How to connect shots ("transition" = how a shot joins the one before it)
- "cut" (the default, about 80 percent of joins): within the same scene or thought. Prefer match cuts:
  end on a shape, color, position or motion and start the next shot on a similar one, so the subject
  stays in the same part of the frame (keep zoom x and y close across the cut).
- "whip": a fast blurred swipe into a new place or a new idea. Always pair it with sfx "whoosh" on the
  same shot. At most one in five joins.
- "zoom": rush into the end of one shot and land the next from close up. For reveals, before/after,
  and the payoff. At most twice per video.
- "dip": a very short fade through black. Only for time passing or the start of a new chapter. Rare.
- Do not repeat the same non-cut transition on two joins in a row.

Timelapse ("speed")
- Use speed 4 to 10 when a clip shows a slow process with no speech that matters: setting something up,
  building, cleaning, cooking, unboxing, a long walk, sky, traffic, people coming and going, light
  changing. Take a long span of the source (for example 12 s at speed 8 = 1.5 s on screen) so the
  change is visible. On-screen length is (out - in) / speed and must be 2.0 s or less.
- Give a timelapse a slow drift: zoom from 1.0 to 1.04..1.08 (or a slow pull-out from 1.08 to 1.0),
  focused on where the change happens. Never a punch-in on a timelapse.
- Its own sound is muted and its speech is not captioned, so never speed up someone talking.
- Usually one or two timelapses per video; more only if the whole video is a process.
- speed 1 for everything else.

Zoom and sound
- Most normal shots get a slow push-in (from 1.0 to 1.04..1.10). On a key word or punchline use a
  punch-in (from 1.0 to 1.25..1.35), at most one in four shots. A slow pull-out (from 1.10 to 1.0)
  suits a reveal. Put the zoom focus (x, y from 0 to 1) on the face or the object.
- "whoosh" on whip joins and on shots that start a new scene (it peaks exactly on the cut), "pop" on
  punch-ins, "riser" at most once, right before the payoff. At most one in three shots has a sound.

Captions
- Emphasis: the key words (nouns, numbers, product names, the one word that carries each phrase) that
  appear big on screen. Roughly one in four spoken words.

""" + layout.RULES + """

Return ONLY a JSON object, no prose:
{"segments":[{"clipId":"...","in":0.0,"out":1.6,"speed":1,"transition":"cut",
"zoom":{"from":1.0,"to":1.06,"x":0.5,"y":0.4},"sfx":null,"captionPosition":"middle","eyes":0.3,
"subject":{"x":0.62,"y":0.55},"keep":{"x":0.66,"y":0.7,"w":0.1,"h":0.06},"why":"few words"}],
"subject" and "keep" are null when there is nothing to follow.
"emphasis":["word"],"hook":"one sentence",
"caption":"post caption: one curiosity-driven line in the creator's language, then 3 to 5 relevant hashtags"}
Times are seconds in the source clip."""

TIMELAPSE_MIN = 8.0  # fallback planner: silent clips at least this long become a timelapse

STOP = set("""a an the and or but if so to of in on at for with from by is are was were be been it its
this that these those i you he she we they me my your our their as not no do does did have has had just
really very like um uh yeah okay ok""".split())


def _words_text(words: list[dict]) -> str:
    return " ".join(f"{w['text']}[{w['start']:.2f}-{w['end']:.2f}]" for w in words)


def _reference_text(ref: dict) -> str:
    lines = [f"EXAMPLE VIDEO to copy the look of: {ref.get('duration') or 0:.1f}s long"]
    if ref.get("width") and ref.get("height"):
        lines[0] += f", {ref['width']}x{ref['height']}"
    if ref.get("shots"):
        studied = ref.get("studied") or ref.get("duration") or 0
        lines.append(f"Measured over its first {studied:.0f}s: {ref['shots']} shots, average "
                     f"{ref.get('averageShot')}s, shortest {ref.get('shortestShot')}s, longest "
                     f"{ref.get('longestShot')}s ({ref['shots'] / max(studied, 1):.2f} cuts per second).")
        if ref.get("cuts"):
            lines.append("Cut times (s): " + ", ".join(f"{t:g}" for t in ref["cuts"][:40]))
    lines.append("It has sound." if ref.get("hasAudio") else "It has no sound.")
    return "\n".join(lines)


def _sheet_text(label: str, tiles: int, every: float) -> str:
    return (f"timeline of {label}: {tiles} tiles, left to right then top to bottom, tile k at about "
            f"k x {every:.2f}s (first tile at 0s):")


def ask_model(clips: list[dict], words_by_clip: dict[str, list[dict]],
              frames: dict[str, list[tuple[float, bytes]]], insights: str = "",
              model: str | None = None, brief: str = "", reference: dict | None = None,
              sheets: dict[str, bytes] | None = None) -> tuple[dict, str]:
    """Returns (the model's plan, the model that made it)."""
    sheets = sheets or {}
    parts: list[tuple] = []
    if brief:
        parts.append(("text", "THE CREATOR'S BRIEF (what this video is and what to look for):\n" + brief))
    if reference:
        parts.append(("text", _reference_text(reference)))
        if sheets.get("reference") and reference.get("tiles"):
            parts.append(("text", _sheet_text("the example video", reference["tiles"], reference["every"])))
            parts.append(("jpeg", sheets["reference"]))
    for i, cl in enumerate(clips, 1):
        size = f" {cl['width']}x{cl['height']}" if cl.get("width") and cl.get("height") else ""
        parts.append(("text", (
            f"CLIP {i} of {len(clips)}: clipId={cl['id']} duration={cl['duration']:.2f}s{size}\n"
            f"Transcript (word[start-end]): {_words_text(words_by_clip.get(cl['id'], [])) or '(no speech)'}")))
        if sheets.get(cl["id"]) and cl.get("sheet"):
            parts.append(("text", _sheet_text(cl["id"], cl["sheet"]["tiles"], cl["sheet"]["every"])))
            parts.append(("jpeg", sheets[cl["id"]]))
        for t, jpg in frames.get(cl["id"], []):
            parts.append(("text", f"frame of {cl['id']} at {t:.1f}s:"))
            parts.append(("jpeg", jpg))
    task = "Plan the edit now."
    if insights:
        task += ("\n\nWhat worked on this creator's best-performing recent videos. Follow it closely: match the "
                 "pacing and the mix of joins, zooms and sounds of their best edits, adapted to this footage. "
                 "The screen layout rules always win over these.\n"
                 + insights)
    parts.append(("text", task))

    text, used = ai.complete(model or ai.DEFAULT_MODEL, STYLE_GUIDE, parts, max_tokens=32000, effort="high")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("model returned no JSON")
    return json.loads(m.group(0)), used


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
        elif dur >= TIMELAPSE_MIN:
            # A long take with no speech: show the whole process as one short timelapse.
            a, b = dur * 0.05, dur * 0.95
            segments.append({
                "clipId": cl["id"], "in": a, "out": b, "speed": min(10.0, (b - a) / 1.6),
                "transition": "whip" if ci > 0 else "cut",
                "zoom": {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.5},
                "sfx": "whoosh" if ci > 0 else None,
            })
            continue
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
                "transition": "whip" if si == 0 and ci > 0 and ci % 2 == 0 else "cut",
            })
    return {"segments": segments, "emphasis": sorted(emphasis)}


def plan(clips: list[dict], words_by_clip: dict[str, list[dict]],
         frames: dict[str, list[tuple[float, bytes]]], insights: str = "",
         model: str | None = None, brief: str = "", reference: dict | None = None,
         sheets: dict[str, bytes] | None = None) -> tuple[dict, str, str, str | None]:
    """Returns (normalized EDL, source, suggested caption, model that planned it).

    source is "ai" or "fallback"; the model is None for the rule-based fallback."""
    durations = {cl["id"]: cl["duration"] for cl in clips}

    def _with_ids(raw: dict) -> dict:
        for s in raw.get("segments", []):
            s["id"] = new_id()
        return raw

    try:
        raw, used = ask_model(clips, words_by_clip, frames, insights, model, brief, reference, sheets)
        raw, source = _with_ids(raw), "ai"
        edl = normalize({**empty(), "segments": raw.get("segments", [])}, durations)
    except Exception:  # noqa: BLE001 - never leave the user without a video
        log.exception("AI planning failed, using fallback planner")
        raw, source, used = _with_ids(fallback_plan(clips, words_by_clip)), "fallback", None
        edl = normalize({**empty(), "segments": raw["segments"]}, durations)
    # Framing is always enforced: the window follows the subject, keeps the key object in view and puts
    # the eyes on the upper-third line where the model saw a face.
    by_id = {s["id"]: s for s in raw.get("segments", [])}
    clip_by_id = {cl["id"]: cl for cl in clips}
    for seg in edl["segments"]:
        r = by_id.get(seg["id"]) or {}
        cl = clip_by_id.get(seg["clipId"]) or {}
        aspect = cl["width"] / cl["height"] if cl.get("width") and cl.get("height") else None
        eyes = r.get("eyes") if isinstance(r.get("eyes"), (int, float)) and (seg.get("speed") or 1) == 1 else None
        seg["cropX"], seg["zoom"] = framing.frame_shot(seg["zoom"], aspect, r.get("subject"), r.get("keep"), eyes)
    emphasis = {re.sub(r"[^\w'-]", "", str(w)).lower() for w in raw.get("emphasis", [])}
    positions = {s["id"]: s["captionPosition"] for s in raw.get("segments", [])
                 if s.get("captionPosition") in ("upper", "middle", "lower")}
    all_words = [w for cl in clips for w in words_by_clip.get(cl["id"], [])]
    edl["captions"] = build_captions(edl["segments"], all_words, emphasis, positions)
    caption = str(raw.get("caption") or "").strip()[:2000]
    if not caption:
        first = " ".join(w["text"] for w in all_words[:14]).strip()
        caption = (first + (" ..." if len(all_words) > 14 else "")) if first else ""
    return edl, source, caption, used
