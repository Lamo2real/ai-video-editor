import pytest

from cutline.edl import EdlError, build_captions, empty, normalize, retime_captions, total_duration


def seg(cid, a, b, **kw):
    return {"id": kw.pop("id", f"{cid}{a}"), "clipId": cid, "in": a, "out": b, **kw}


def test_normalize_caps_shots_at_two_seconds_and_clamps_to_clip():
    edl = normalize({**empty(), "segments": [seg("a", 0, 5), seg("b", 3.5, 9)]}, {"a": 10, "b": 4})
    a, b = edl["segments"]
    assert a["out"] - a["in"] == pytest.approx(2.0)
    assert b["out"] == 4 and b["in"] == pytest.approx(3.5)


def test_normalize_drops_unknown_clips_and_tiny_shots_and_bad_values():
    edl = normalize({**empty(), "segments": [
        seg("x", 0, 1), seg("a", 1, 1.1), seg("a", 0, 1, zoom={"from": 3, "to": -1}, sfx="boom")]}, {"a": 5})
    assert len(edl["segments"]) == 1
    s = edl["segments"][0]
    assert s["zoom"]["from"] == 1.4 and s["zoom"]["to"] == 1.0 and s["sfx"] is None


def test_normalize_rejects_empty():
    with pytest.raises(EdlError):
        normalize({**empty(), "segments": []}, {"a": 3})
    with pytest.raises(EdlError):
        normalize("nope", {})


def test_duplicate_ids_are_replaced():
    edl = normalize({**empty(), "segments": [seg("a", 0, 1, id="s"), seg("a", 1, 2, id="s")]}, {"a": 5})
    assert len({s["id"] for s in edl["segments"]}) == 2


WORDS = [
    {"text": "These", "start": 0.1, "end": 0.3, "clipId": "a"},
    {"text": "are", "start": 0.3, "end": 0.5, "clipId": "a"},
    {"text": "non-negotiable.", "start": 0.5, "end": 1.2, "clipId": "a"},
    {"text": "Soft", "start": 2.1, "end": 2.4, "clipId": "a"},
    {"text": "lighting", "start": 2.4, "end": 2.9, "clipId": "a"},
]


def test_build_captions_groups_phrases_and_marks_emphasis():
    segs = [seg("a", 0, 1.5), seg("a", 2.0, 3.0)]
    caps = build_captions(segs, WORDS, {"non-negotiable", "lighting"})
    assert [[w["text"] for w in c["words"]] for c in caps] == [["These", "are", "non-negotiable."], ["Soft", "lighting"]]
    assert caps[0]["words"][2]["emphasis"] and not caps[0]["words"][0]["emphasis"]
    # Second phrase starts on the output timeline: 1.5 s of shot one, then 0.1 s into shot two.
    assert caps[1]["start"] == pytest.approx(1.6)
    assert caps[-1]["end"] <= total_duration(segs) + 1e-9


def test_retime_follows_reordered_shots_and_drops_cut_words():
    segs = [seg("a", 0, 1.5), seg("a", 2.0, 3.0)]
    caps = build_captions(segs, WORDS, set())
    swapped = [segs[1], seg("a", 0.4, 1.5)]  # "These are" trimmed away, order flipped
    out = retime_captions(swapped, caps)
    texts = [w["text"] for c in out for w in c["words"]]
    assert texts == ["Soft", "lighting", "non-negotiable."]
    assert out[0]["start"] == pytest.approx(0.1)
    assert out[1]["words"][0]["start"] == pytest.approx(1.0 + 0.1)


def test_speed_lets_a_long_take_become_a_short_timelapse():
    edl = normalize({**empty(), "segments": [
        {"clipId": "a", "in": 0, "out": 30, "speed": 50, "transition": "whip"},
        {"clipId": "a", "in": 0, "out": 6, "speed": 1, "transition": "bogus"},
    ]}, {"a": 40.0})
    tl, normal = edl["segments"]
    assert tl["speed"] == 12 and tl["out"] == 24 and tl["transition"] == "cut"  # first shot has nothing before it
    assert normal["out"] == 2.0 and normal["transition"] == "cut"
    assert total_duration(edl["segments"]) == 4.0


def test_speech_inside_a_timelapse_is_not_captioned():
    segs = normalize({**empty(), "segments": [{"clipId": "a", "in": 0, "out": 16, "speed": 8}]},
                     {"a": 20.0})["segments"]
    assert build_captions(segs, [{"text": "hello", "start": 1.0, "end": 1.3, "clipId": "a"}], set()) == []
