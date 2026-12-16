import json

import pytest

from cutline import api, captions, pipeline, planner


def test_parse_transcript_attaches_punctuation():
    data = {"results": {"items": [
        {"type": "pronunciation", "start_time": "0.1", "end_time": "0.4", "alternatives": [{"content": "Hello"}]},
        {"type": "punctuation", "alternatives": [{"content": ","}]},
        {"type": "pronunciation", "start_time": "0.5", "end_time": "0.9", "alternatives": [{"content": "world"}]},
    ]}}
    words = pipeline.parse_transcript(data, "c1")
    assert [w["text"] for w in words] == ["Hello,", "world"]
    assert words[1]["start"] == 0.5 and words[0]["clipId"] == "c1"


def test_ass_reveals_word_by_word_with_big_key_words():
    caps = [{"start": 0.0, "end": 1.5, "position": "lower", "words": [
        {"text": "it", "start": 0.0, "end": 0.2, "emphasis": False},
        {"text": "changes", "start": 0.2, "end": 0.6, "emphasis": False},
        {"text": "everything", "start": 0.6, "end": 1.2, "emphasis": True}]}]
    ass = captions.build_ass(caps)
    lines = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
    assert len(lines) == 3
    assert "EVERYTHING" in lines[2] and "ExtraBold" in lines[2] and "EVERYTHING" not in lines[1]
    assert lines[2].startswith("Dialogue: 0,0:00:00.60,0:00:01.50")


def test_big_size_shrinks_long_words():
    assert captions.big_size("MOOD") == captions.BIG_MAX
    assert captions.big_size("PRODUCTIVITY") < captions.BIG_MAX


def test_fallback_plan_respects_rules():
    clips = [{"id": "a", "duration": 6.0}, {"id": "b", "duration": 4.0}]
    words = {"a": [{"text": w, "start": i * 0.4, "end": i * 0.4 + 0.35, "clipId": "a"}
                   for i, w in enumerate("this lamp changes the whole apartment mood tonight".split())]}
    raw = planner.fallback_plan(clips, words)
    assert all(s["out"] - s["in"] <= 2.0 + 1e-9 for s in raw["segments"])
    assert {s["clipId"] for s in raw["segments"]} == {"a", "b"}
    assert "apartment" in raw["emphasis"]


def test_plan_falls_back_when_model_fails(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("no bedrock here")
    monkeypatch.setattr(planner, "ask_model", boom)
    clips = [{"id": "a", "duration": 3.0}]
    words = {"a": [{"text": "Amazing", "start": 0.2, "end": 0.8, "clipId": "a"}]}
    edl, source, caption, used = planner.plan(clips, words, {})
    assert caption.startswith("Amazing")
    assert used is None and source == "fallback" and edl["segments"] and edl["captions"][0]["words"][0]["emphasis"]


def _event(method, path, body=None):
    return {"rawPath": "/api" + path, "body": json.dumps(body) if body is not None else None,
            "requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": {"sub": "u1"}}}}}


def test_api_routes_and_errors(monkeypatch):
    project = {"id": "abcdef123456", "title": "T", "status": "draft", "clips": [], "edl": None}
    monkeypatch.setattr(api.store, "get", lambda uid, pid: project if pid == project["id"] else None)
    monkeypatch.setattr(api.store, "public", lambda p: {"id": p["id"]})
    r = api.handler(_event("GET", "/projects/abcdef123456"), None)
    assert r["statusCode"] == 200 and json.loads(r["body"]) == {"id": "abcdef123456"}
    r = api.handler(_event("GET", "/projects/ffffff000000"), None)
    assert r["statusCode"] == 404
    r = api.handler(_event("POST", "/projects/abcdef123456/generate"), None)
    assert r["statusCode"] == 400 and "clip" in json.loads(r["body"])["error"]
    r = api.handler(_event("POST", "/projects/abcdef123456/clips", {"contentType": "text/plain"}), None)
    assert r["statusCode"] == 400
    assert api.handler(_event("GET", "/nope"), None)["statusCode"] == 404


@pytest.mark.parametrize("status", ["processing"])
def test_busy_project_rejects_changes(monkeypatch, status):
    from cutline.common import now_iso
    project = {"id": "abcdef123456", "title": "T", "status": status, "clips": [], "edl": None, "updatedAt": now_iso()}
    monkeypatch.setattr(api.store, "get", lambda uid, pid: project)
    r = api.handler(_event("DELETE", "/projects/abcdef123456"), None)
    assert r["statusCode"] == 409



def test_monetization_progress_and_estimates():
    from cutline import monetization
    out = {m["platform"]: m for m in monetization.evaluate({
        "youtube": {"followers": 400, "followersPerDay": 10, "shortsViews90": 2_000_000, "watchHours365": 50},
        "tiktok": {"followers": 12_000, "views30": 150_000},
        "facebook": {"followers": 10}})}
    yt = out["youtube"]
    assert yt["status"] == "in_progress" and yt["estimate"] == "About 9 weeks at your current pace"
    assert out["tiktok"]["status"] == "eligible"
    assert out["instagram"]["status"] == "not_connected"
    assert out["facebook"]["status"] == "invite_only"


def test_oauth_callback_redirects_with_error(monkeypatch):
    monkeypatch.setenv("APP_ORIGIN", "https://app.example")
    ev = {"rawPath": "/api/oauth/youtube/callback", "queryStringParameters": {"error": "access_denied"},
          "requestContext": {"http": {"method": "GET"}}}
    r = api.handler(ev, None)
    assert r["statusCode"] == 302 and r["headers"]["location"].startswith("https://app.example/#/settings?error=")


def test_publish_requires_connection(monkeypatch):
    project = {"id": "abcdef123456", "title": "T", "status": "ready", "clips": [], "edl": {}, "render": {"key": "k"}}
    monkeypatch.setattr(api.store, "get", lambda uid, pid: project)
    monkeypatch.setattr(api.social, "list_connections", lambda uid: [{"platform": "youtube", "status": "not_connected"}])
    r = api.handler(_event("POST", "/projects/abcdef123456/publish", {"platforms": ["youtube"], "caption": "hi"}), None)
    assert r["statusCode"] == 400 and "Settings" in json.loads(r["body"])["error"]


def test_youtube_title_adds_shorts_tag():
    from cutline import platforms
    assert platforms._title("Soft lighting changes everything #home #decor") == "Soft lighting changes everything #Shorts"


def test_fallback_turns_a_long_silent_take_into_a_timelapse():
    from cutline.edl import empty, normalize, total_duration
    clips = [{"id": "a", "duration": 5.0}, {"id": "b", "duration": 30.0}]
    words = {"a": [{"text": "watch", "start": 0.2, "end": 0.5, "clipId": "a"},
                   {"text": "this", "start": 0.6, "end": 0.9, "clipId": "a"}]}
    raw = planner.fallback_plan(clips, words)
    edl = normalize({**empty(), "segments": raw["segments"]}, {"a": 5.0, "b": 30.0})
    tl = edl["segments"][-1]
    assert tl["clipId"] == "b" and tl["speed"] > 4 and tl["transition"] == "whip"
    assert all(s["out"] - s["in"] <= 2.0 * s["speed"] + 1e-9 for s in edl["segments"])
    assert total_duration(edl["segments"]) < 5
