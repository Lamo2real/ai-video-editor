from cutline import captions, layout, planner
from cutline.edl import build_captions


def test_rules_are_always_in_the_editor_prompt():
    assert layout.RULES in planner.STYLE_GUIDE
    assert '"eyes"' in planner.STYLE_GUIDE
    for words in ("upper third", "middle", "buttons", "description"):
        assert words in planner.STYLE_GUIDE


def test_captions_default_to_the_middle_band():
    segs = [{"id": "a", "clipId": "c", "in": 0.0, "out": 2.0, "speed": 1.0}]
    words = [{"text": "hello", "start": 0.1, "end": 0.4, "clipId": "c"}]
    caps = build_captions(segs, words, set())
    assert caps and caps[0]["position"] == "middle"


def test_caption_sits_in_the_text_band_and_stays_safe():
    ass = captions.build_ass([{"start": 0, "end": 1, "position": "middle",
                               "words": [{"text": "this simple", "start": 0, "end": 1}]}])
    y = int(ass.split(r"\pos(540,")[1].split(")")[0]) / captions.H
    assert layout.TEXT_BAND[0] <= y <= layout.TEXT_BAND[1]
    for pos in ("upper", "middle", "lower"):
        long = [{"text": w, "start": 0, "end": 1, "emphasis": True} for w in "a very long caption line".split()]
        h = captions.block_height(long)
        c = layout.caption_center(pos, h)
        assert c - h / 2 >= layout.SAFE_TEXT_Y[0] - 1e-9 and c + h / 2 <= layout.SAFE_TEXT_Y[1] + 1e-9


def test_caption_lines_fit_inside_the_side_buttons():
    for n in (4, 12, 20):
        line = "W" * n
        assert captions.CAPS_EM * len(line) * captions.big_size(line) <= captions.SAFE_WIDTH + 1
    # Anything longer wraps inside the safe margins instead of running under the buttons.
    assert "WrapStyle: 0" in captions.HEADER and f",{captions.MARGIN},{captions.MARGIN}," in captions.HEADER


def test_eyes_too_high_are_moved_down_to_the_line():
    zoom = {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.45}
    out = layout.frame_for_eyes(zoom, 0.30)
    assert out["from"] > 1.0 and out["to"] - out["from"] >= 0.06 - 1e-9  # push-in kept
    assert abs(layout.eyes_on_screen(0.30, out["from"], out["y"]) - layout.EYE_LINE) < 0.02


def test_eyes_too_low_are_moved_up():
    out = layout.frame_for_eyes({"from": 1.0, "to": 1.08, "x": 0.5, "y": 0.45}, 0.40)
    assert abs(layout.eyes_on_screen(0.40, out["from"], out["y"]) - layout.EYE_LINE) < 0.02


def test_eyes_already_right_or_unknown_leave_the_shot_alone():
    zoom = {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.45}
    assert layout.frame_for_eyes(zoom, 0.34) == zoom
    assert layout.frame_for_eyes(zoom, None) == zoom


def test_extreme_eyes_never_zoom_past_the_limit():
    out = layout.frame_for_eyes({"from": 1.0, "to": 1.35, "x": 0.5, "y": 0.45}, 0.10)
    assert out["from"] <= layout.BASE_ZOOM_MAX and out["to"] <= layout.ZOOM_MAX


def test_planner_applies_eye_framing(monkeypatch):
    clips = [{"id": "c", "duration": 10.0}]
    plan = {"segments": [{"clipId": "c", "in": 0, "out": 1.5, "zoom": {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.4},
                          "eyes": 0.22}], "emphasis": []}
    monkeypatch.setattr(planner, "ask_model", lambda *a, **k: (plan, "m"))
    edl, source, _, _ = planner.plan(clips, {"c": []}, {})
    z = edl["segments"][0]["zoom"]
    assert source == "ai" and z["from"] > 1.0
    assert layout.eyes_on_screen(0.22, z["from"], z["y"]) > 0.22
