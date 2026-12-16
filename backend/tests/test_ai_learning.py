from datetime import datetime, timedelta, timezone

import pytest
from botocore.exceptions import ClientError

from cutline import ai, learning, planner

NOW = datetime(2026, 12, 16, tzinfo=timezone.utc)


def _ago(days):
    return (NOW - timedelta(days=days)).isoformat()


def _seg(length, speed=1, transition="cut", zoom=None, sfx=None):
    return {"clipId": "a", "in": 0, "out": length * speed, "speed": speed, "transition": transition,
            "zoom": zoom or {"from": 1.0, "to": 1.0}, "sfx": sfx}


# ---- models ---------------------------------------------------------------------------------------

def test_astra_is_the_default_and_fable_the_fallback():
    assert ai.DEFAULT_MODEL == "global.openai.gpt-6.3-astra"
    assert ai.FALLBACK_MODEL in ai.BY_ID and not ai.is_claude(ai.DEFAULT_MODEL)


def test_complete_falls_back_when_the_chosen_model_fails(monkeypatch):
    calls = []

    def converse(model, *_a):
        calls.append(model)
        raise ClientError({"Error": {"Code": "AccessDeniedException", "Message": "no access"}}, "Converse")

    def claude(model, *_a):
        calls.append(model)
        return '{"segments": []}'

    monkeypatch.setattr(ai, "_call_converse", converse)
    monkeypatch.setattr(ai, "_call_claude", claude)
    text, used = ai.complete(ai.DEFAULT_MODEL, "sys", [("text", "hi")])
    assert calls == [ai.DEFAULT_MODEL, ai.FALLBACK_MODEL] and used == ai.FALLBACK_MODEL and text


def test_planner_reports_the_model_that_answered(monkeypatch):
    monkeypatch.setattr(ai, "complete", lambda *a, **k: ('{"segments": [{"clipId": "a", "in": 0, "out": 1.5}]}',
                                                         "global.anthropic.claude-opus-5-5"))
    edl, source, _cap, used = planner.plan([{"id": "a", "duration": 3.0}], {"a": []}, {}, model=ai.DEFAULT_MODEL)
    assert source == "ai" and used == "global.anthropic.claude-opus-5-5" and len(edl["segments"]) == 1


def test_only_missing_or_forbidden_models_count_as_unreachable():
    def err(code, msg):
        return ClientError({"Error": {"Code": code, "Message": msg}}, "Converse")
    assert ai._unreachable(err("AccessDeniedException", "You don't have access to the model"))
    assert ai._unreachable(err("ValidationException", "The provided model identifier is invalid."))
    assert not ai._unreachable(err("ValidationException", "maxTokens is too small"))
    assert not ai._unreachable(err("ThrottlingException", "slow down"))


def test_images_are_thinned_evenly_with_their_labels():
    parts = []
    for i in range(48):
        parts += [("text", f"frame of a at {i}.0s:"), ("jpeg", b"x")]
    parts.append(("text", "Plan the edit now."))
    out = ai._thin_images(parts, 20)
    assert sum(p[0] == "jpeg" for p in out) == 20
    assert all(out[i][1].startswith("frame of") for i in range(len(out)) if i + 1 < len(out) and out[i + 1][0] == "jpeg")
    assert out[-1] == ("text", "Plan the edit now.")


def test_unknown_models_are_refused():
    with pytest.raises(ValueError):
        ai.set_user_model("u1", "gpt-1")


# ---- learning -------------------------------------------------------------------------------------

def test_score_prefers_a_recent_hit_and_rewards_engagement():
    fresh = learning.score({"views": 9000, "likes": 0, "comments": 0, "shares": 0}, 7)
    old = learning.score({"views": 10000, "likes": 0, "comments": 0, "shares": 0}, 50)
    engaged = learning.score({"views": 9000, "likes": 900, "comments": 90, "shares": 90}, 7)
    assert fresh > old and engaged > fresh and learning.score({"views": 0}, 3) == 0


def test_rank_uses_recent_weeks_unless_too_few():
    rows = [{"project": {"title": t}, "totals": {"views": v}, "publishedAt": _ago(d)}
            for t, v, d in [("new1", 500, 3), ("new2", 1200, 10), ("new3", 100, 20), ("ancient", 99999, 200)]]
    assert [r["project"]["title"] for r in learning.rank(rows, NOW)] == ["new2", "new1", "new3"]
    assert learning.rank(rows[2:], NOW)[0]["project"]["title"] == "ancient"


def test_profile_and_example_describe_the_best_edits():
    edl = {"segments": [_seg(1.2), _seg(1.4, transition="whip", sfx="whoosh"),
                        _seg(1.6, speed=8, zoom={"from": 1.0, "to": 1.06}), _seg(1.0, zoom={"from": 1.0, "to": 1.3})]}
    p = learning.style_profile([edl])
    assert p["shots"] == 4 and p["timelapses"] == 1 and p["zoomShare"] == 0.5 and p["sfxShare"] == 0.25
    assert p["joins"]["cut"] == pytest.approx(0.67, abs=0.01) and p["joins"]["whip"] == pytest.approx(0.33, abs=0.01)
    text = learning.profile_text(p)
    assert "4 shots" in text and "1 timelapse" in text and "whips" in text
    ex = learning.example_edit(edl)
    assert ex[1] == "shot 2: 1.4s, whip, sound whoosh" and "timelapse 8x" in ex[2]
    brief = learning.brief("Open with the result.", p, ex, "Kitchen reveal")
    assert "Open with the result." in brief and "Kitchen reveal" in brief and "shot 3:" in brief
    assert learning.style_profile([]) == {} and learning.brief("", {}, []) == ""


class _Table:
    def __init__(self, item=None, fail=False):
        self.item, self.fail, self.saved = item, fail, None

    def get_item(self, Key):
        if self.fail:
            raise RuntimeError("table down")
        return {"Item": self.item} if self.item else {}

    def put_item(self, Item):
        self.saved = Item


def test_model_check_answers_fast_when_a_model_is_slow(monkeypatch):
    import time as _t
    table = _Table()
    monkeypatch.setattr(ai.c, "table", lambda: table)
    monkeypatch.setattr(ai, "PROBE_BUDGET", 0.2)
    monkeypatch.setattr(ai, "_probe", lambda m: (_t.sleep(2), False)[1] if "astra" in m else "opus" not in m)
    start = _t.time()
    status = ai.availability()
    assert _t.time() - start < 1.5
    assert status["global.openai.gpt-6.3-astra"] is True  # still checking: not shown as off
    assert status["global.anthropic.claude-opus-5-5"] is False
    assert table.saved is None  # an unfinished check is not cached


def test_model_check_never_fails_the_settings_screen(monkeypatch):
    monkeypatch.setattr(ai.c, "table", lambda: _Table(fail=True))
    assert all(ai.availability().values())
