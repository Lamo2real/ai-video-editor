"""Learns from a creator's best-performing recent edits, so the next edits copy what worked.

Pure functions: social.learn_user feeds in projects with their stats and stores what comes out; the
pipeline turns it into a brief for the editor model.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from statistics import median

RECENT_DAYS = 56          # look at the last 8 weeks first
MIN_RECENT = 3            # fewer than this recently: use every published video
TRANSITIONS = ("cut", "whip", "zoom", "dip")


def _age_days(published: str | None, now: datetime) -> float:
    if not published:
        return 1.0
    t = datetime.fromisoformat(published.replace("Z", "+00:00"))
    return max(1.0, (now - t).total_seconds() / 86400)


def score(totals: dict, age_days: float) -> float:
    """Views, adjusted for how long the video has been up, boosted by engagement.

    Dividing by the square root of age keeps a week-old hit ahead of a month-old video with
    slightly more views, without letting a one-day-old video win on almost nothing."""
    views = totals.get("views", 0)
    if views <= 0:
        return 0.0
    engaged = totals.get("likes", 0) + totals.get("comments", 0) + 2 * totals.get("shares", 0)
    return views / math.sqrt(age_days) * (1 + 5 * min(1.0, engaged / views))


def _seg_len(s: dict) -> float:
    return (s["out"] - s["in"]) / float(s.get("speed") or 1)


def _zoomed(s: dict) -> bool:
    z = s.get("zoom") or {}
    return abs(float(z.get("to", 1)) - float(z.get("from", 1))) > 0.02 or float(z.get("to", 1)) > 1.05


def edit_facts(edl: dict) -> dict:
    """The measurable choices of one edit."""
    segs = edl.get("segments") or []
    lens = [_seg_len(s) for s in segs]
    joins = [s.get("transition") or "cut" for s in segs[1:]]
    caps = edl.get("captions") or []
    return {
        "shots": len(segs),
        "length": round(sum(lens), 1),
        "avgShot": round(sum(lens) / len(lens), 2) if lens else 0,
        "zoomShare": round(sum(map(_zoomed, segs)) / len(segs), 2) if segs else 0,
        "sfxShare": round(sum(1 for s in segs if s.get("sfx")) / len(segs), 2) if segs else 0,
        "joins": {t: round(joins.count(t) / len(joins), 2) for t in TRANSITIONS} if joins else {},
        "timelapses": sum(1 for s in segs if float(s.get("speed") or 1) > 1),
        "hook": " ".join(w["text"] for cap in caps[:2] for w in cap.get("words", [])),
    }


def rank(rows: list[dict], now: datetime | None = None) -> list[dict]:
    """rows: {"project", "totals", "publishedAt"}. Returns them scored, best first, recent ones only
    unless too few were published recently."""
    now = now or datetime.now(timezone.utc)
    scored = []
    for r in rows:
        age = _age_days(r.get("publishedAt"), now)
        scored.append({**r, "ageDays": round(age, 1), "score": round(score(r["totals"], age), 2)})
    recent = [r for r in scored if r["ageDays"] <= RECENT_DAYS]
    pool = recent if len(recent) >= MIN_RECENT else scored
    return sorted(pool, key=lambda r: r["score"], reverse=True)


def top_count(n: int) -> int:
    return max(1, min(5, n // 3 or 1))


def style_profile(edls: list[dict]) -> dict:
    """Typical choices across the best edits (medians, so one odd video does not dominate)."""
    facts = [edit_facts(e) for e in edls if (e or {}).get("segments")]
    if not facts:
        return {}
    med = lambda k: round(median(f[k] for f in facts), 2)  # noqa: E731
    joins = {t: round(median(f["joins"].get(t, 0) for f in facts), 2) for t in TRANSITIONS}
    total = sum(joins.values()) or 1
    return {
        "videos": len(facts), "shots": round(med("shots")), "length": med("length"), "avgShot": med("avgShot"),
        "zoomShare": med("zoomShare"), "sfxShare": med("sfxShare"),
        "joins": {t: round(v / total, 2) for t, v in joins.items()},
        "timelapses": round(med("timelapses")),
    }


def profile_text(p: dict) -> str:
    """One plain sentence a person can read on the Stats screen."""
    if not p:
        return ""
    joins = [f"{round(v * 100)}% {t}s" if t != "zoom" else f"{round(v * 100)}% zoom throughs"
             for t, v in sorted(p["joins"].items(), key=lambda kv: -kv[1]) if v >= 0.05]
    parts = [
        f"about {p['shots']} shots of {p['avgShot']:.1f} s, {p['length']:.0f} s in total",
        f"zoom on {round(p['zoomShare'] * 100)}% of shots",
        f"a sound on {round(p['sfxShare'] * 100)}%",
    ]
    if joins:
        parts.append("joins: " + ", ".join(joins))
    if p.get("timelapses"):
        parts.append(f"{p['timelapses']} timelapse" + ("s" if p["timelapses"] > 1 else ""))
    n = p["videos"]
    return f"Your best {'edit uses' if n == 1 else f'{n} edits use'} " + "; ".join(parts) + "."


def example_edit(edl: dict, limit: int = 30) -> list[str]:
    """The best video's edit, shot by shot, short enough to show the editor model."""
    out = []
    for i, s in enumerate((edl.get("segments") or [])[:limit]):
        bits = [f"{_seg_len(s):.1f}s"]
        if i:
            bits.append(s.get("transition") or "cut")
        if float(s.get("speed") or 1) > 1:
            bits.append(f"timelapse {float(s['speed']):g}x")
        if _zoomed(s):
            z = s.get("zoom") or {}
            bits.append(f"zoom {float(z.get('from', 1)):g}->{float(z.get('to', 1)):g}")
        if s.get("sfx"):
            bits.append(f"sound {s['sfx']}")
        out.append(f"shot {i + 1}: " + ", ".join(bits))
    return out


def brief(rules: str, profile: dict, example: list[str], example_title: str = "") -> str:
    """What the editor model is told about this creator's best recent work."""
    parts = []
    if rules:
        parts.append("Rules learned from their results:\n" + rules)
    if profile:
        parts.append("Targets from their best recent edits: " + profile_text(profile))
    if example:
        head = f'Their best recent video ("{example_title}"), shot by shot. Use its rhythm, not its content:'
        parts.append(head + "\n" + "\n".join(example))
    return "\n\n".join(parts)
