"""Monetization programs per platform and how close the creator is.

Thresholds are what each platform published as of CHECKED_AT. They change: the weekly learning job does
not touch them, so review this file when a platform announces new rules.
"""
from __future__ import annotations

import math

CHECKED_AT = "2026-12-14"

YOUTUBE = "https://support.google.com/youtube/answer/72851"
TIKTOK = "https://support.tiktok.com/en/business-and-creator/creator-rewards-program"
INSTAGRAM = "https://help.instagram.com/"
FACEBOOK = "https://www.facebook.com/business/help/"


def _req(label, current, target, unit):
    return {"label": label, "current": current, "target": target, "unit": unit,
            "met": current is not None and current >= target}


def _estimate(current: float | None, target: float, per_day: float | None) -> str | None:
    if current is None or current >= target or not per_day or per_day <= 0:
        return None
    days = math.ceil((target - current) / per_day)
    if days <= 14:
        return f"About {days} days at your current pace"
    if days <= 90:
        return f"About {math.ceil(days / 7)} weeks at your current pace"
    months = math.ceil(days / 30)
    return f"About {months} months at your current pace" if months <= 36 else "More than 3 years at your current pace"


def _status(reqs, connected=True):
    if not connected:
        return "not_connected"
    return "eligible" if all(r["met"] for r in reqs) else "in_progress"


def evaluate(acct: dict[str, dict]) -> list[dict]:
    """acct: platform -> latest account metrics (see stats.collect)."""
    out = []

    yt = acct.get("youtube")
    subs = yt.get("followers") if yt else None
    hours = yt.get("watchHours365") if yt else None
    shorts90 = yt.get("shortsViews90") if yt else None
    subs_day = yt.get("followersPerDay") if yt else None
    shorts_reqs = [_req("Subscribers", subs, 1000, "subscribers"),
                   _req("Shorts views in the last 90 days", shorts90, 10_000_000, "views")]
    out.append({
        "platform": "youtube", "program": "YouTube Partner Program (ad revenue)",
        "status": "eligible" if yt and subs is not None and subs >= 1000 and (
            (shorts90 or 0) >= 10_000_000 or (hours or 0) >= 4000) else _status(shorts_reqs, bool(yt)),
        "requirements": shorts_reqs + [_req("Or: watch hours in the last 12 months", hours, 4000, "hours")],
        "estimate": _estimate(subs, 1000, subs_day),
        "note": "You also need 2-Step Verification, no active strikes and an AdSense account. "
                "A lower tier at 500 subscribers unlocks fan funding and Shopping.",
        "sourceUrl": YOUTUBE, "checkedAt": CHECKED_AT,
    })

    tt = acct.get("tiktok")
    f = tt.get("followers") if tt else None
    reqs = [_req("Followers", f, 10_000, "followers"),
            _req("Views in the last 30 days", tt.get("views30") if tt else None, 100_000, "views")]
    out.append({
        "platform": "tiktok", "program": "Creator Rewards Program", "status": _status(reqs, bool(tt)),
        "requirements": reqs, "estimate": _estimate(f, 10_000, tt.get("followersPerDay") if tt else None),
        "note": "Only videos longer than 1 minute earn. You must be 18 or older, in a supported country, "
                "with a personal (not business) account.",
        "sourceUrl": TIKTOK, "checkedAt": CHECKED_AT,
    })

    ig = acct.get("instagram")
    f = ig.get("followers") if ig else None
    reqs = [_req("Followers for gifts on Reels", f, 500, "followers"),
            _req("Followers for subscriptions", f, 10_000, "followers")]
    out.append({
        "platform": "instagram", "program": "Gifts and subscriptions", "status": _status(reqs[:1], bool(ig)),
        "requirements": reqs, "estimate": _estimate(f, 500 if (f or 0) < 500 else 10_000,
                                                    ig.get("followersPerDay") if ig else None),
        "note": "Needs a professional account, age 18 or older and an eligible country. Reels bonuses are invite only.",
        "sourceUrl": INSTAGRAM, "checkedAt": CHECKED_AT,
    })

    fb = acct.get("facebook")
    out.append({
        "platform": "facebook", "program": "Content Monetization",
        "status": "invite_only" if fb else "not_connected",
        "requirements": [],
        "estimate": None,
        "note": "Meta invites creators and publishes no follower target. Keep posting original Reels of 10 seconds "
                "or more from a Page that is at least 30 days old.",
        "sourceUrl": FACEBOOK, "checkedAt": CHECKED_AT,
    })
    return out
