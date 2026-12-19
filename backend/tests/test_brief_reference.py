import json

import pytest

from cutline import ai, api, ffmpeg, framing, layout, planner

WIDE = 16 / 9


# ---- framing: subject centred, key object always in view ----------------------------------------

def visible(crop_x, aspect):
    vw = framing.visible_width(aspect)
    x0 = crop_x * (1 - vw)
    return x0, x0 + vw


def test_wide_footage_follows_the_player():
    crop_x, _ = framing.frame_shot({"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.5}, WIDE, {"x": 0.8, "y": 0.5})
    lo, hi = visible(crop_x, WIDE)
    assert abs((lo + hi) / 2 - 0.8) < 0.01


def test_the_ball_never_leaves_the_frame():
    # Player on the far right, ball moving through the middle: the ball wins over centring.
    crop_x, _ = framing.frame_shot({"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.5}, WIDE,
                                   {"x": 0.9, "y": 0.5}, {"x": 0.55, "y": 0.7, "w": 0.06, "h": 0.05})
    lo, hi = visible(crop_x, WIDE)
    assert lo < 0.52 and 0.58 < hi


def test_too_much_zoom_is_eased_off_to_keep_the_ball():
    zoom = {"from": 1.0, "to": 1.35, "x": 0.5, "y": 0.5}
    _, out = framing.frame_shot(zoom, 9 / 16, {"x": 0.5, "y": 0.4}, {"x": 0.5, "y": 0.4, "w": 0.9, "h": 0.1})
    size = 1 / max(out["from"], out["to"])
    lo = (1 - size) * out["x"]
    assert out["to"] < 1.35 and lo <= 0.05 + 1e-6 and lo + size >= 0.95 - 1e-6


def test_zoom_focus_lands_on_the_subject_in_portrait_footage():
    crop_x, out = framing.frame_shot({"from": 1.0, "to": 1.3, "x": 0.5, "y": 0.5}, 9 / 16, {"x": 0.42, "y": 0.55})
    size = 1 / 1.3
    lo_x, lo_y = (1 - size) * out["x"], (1 - size) * out["y"]
    assert crop_x == 0.5
    assert abs(lo_x + size / 2 - 0.42) < 0.01 and abs(lo_y + size / 2 - 0.55) < 0.01


def test_nothing_to_follow_changes_nothing():
    zoom = {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.45}
    assert framing.frame_shot(zoom, WIDE) == (0.5, zoom)
    assert framing.frame_shot(zoom, WIDE, {"x": "left"}, None) == (0.5, zoom)


def test_eyes_rule_still_applies_with_a_subject():
    _, out = framing.frame_shot({"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.45}, 9 / 16, {"x": 0.5, "y": 0.3}, None, 0.30)
    assert abs(layout.eyes_on_screen(0.30, out["from"], out["y"]) - layout.EYE_LINE) < 0.02


# ---- the planner sees the brief, the example and the timelines ---------------------------------

def test_brief_example_and_timelines_reach_the_model(monkeypatch):
    seen = {}

    def fake_complete(model, system, parts, **_):
        seen["system"], seen["parts"] = system, parts
        return json.dumps({"segments": [{"clipId": "c", "in": 1, "out": 2.5, "subject": {"x": 0.8, "y": 0.5},
                                         "keep": {"x": 0.75, "y": 0.6}}]}), model
    monkeypatch.setattr(ai, "complete", fake_complete)
    clips = [{"id": "c", "duration": 20.0, "width": 1920, "height": 1080,
              "sheet": {"key": "k", "tiles": 16, "every": 1.25}}]
    ref = {"duration": 30, "studied": 30, "shots": 20, "averageShot": 1.5, "shortestShot": 0.6,
           "longestShot": 2.4, "cuts": [1.2, 2.9], "hasAudio": True, "tiles": 16, "every": 1.9}
    edl, source, _, _ = planner.plan(clips, {"c": []}, {}, model="m",
                                     brief="Football. Find the dribbles and the goal.", reference=ref,
                                     sheets={"c": b"jpg", "reference": b"ref"})
    text = "\n".join(p[1] for p in seen["parts"] if p[0] == "text")
    assert source == "ai"
    assert "Find the dribbles and the goal" in text and "20 shots, average 1.5s" in text
    assert "timeline of c" in text and "timeline of the example video" in text
    assert "dribbling past defenders" in seen["system"] and '"keep"' in seen["system"]
    seg = edl["segments"][0]
    lo, hi = visible(seg["cropX"], WIDE)
    assert seg["cropX"] > 0.5 and lo < 0.75 < hi


def test_timelines_survive_the_image_limit():
    parts = [("text", "timeline of a:"), ("jpeg", b"A")]
    parts += [x for k in range(30) for x in (("text", f"frame of c at {k}s:"), ("jpeg", bytes([k])))]
    out = ai._thin_images(parts, 5)
    assert sum(p[0] == "jpeg" for p in out) == 5 and ("jpeg", b"A") in out
    assert all(not (a[0] == "text" and b[0] == "text" and a[1].startswith("frame of"))
               for a, b in zip(out, out[1:]))


# ---- API: brief and example video -------------------------------------------------------------

class FakeS3Objects:
    def __init__(self):
        self.deleted = []

    def head_object(self, **_):
        return {}

    def delete_object(self, Key, **_):
        self.deleted.append(Key)


@pytest.fixture
def project(monkeypatch):
    p = {"id": "abcdef123456", "title": "T", "status": "draft", "stage": None, "error": None,
         "createdAt": "x", "updatedAt": "x", "clips": [], "edl": None, "render": None, "voiceover": None}
    s3 = FakeS3Objects()

    def update(_uid, _pid, **fields):
        p.update(fields)
        return dict(p)
    monkeypatch.setattr(api.store, "get", lambda *_: dict(p))
    monkeypatch.setattr(api.store, "update", update)
    monkeypatch.setattr(api.c, "s3", lambda: s3)
    monkeypatch.setattr(api.c, "presign_put", lambda key, _t: "https://upload/" + key)
    monkeypatch.setattr(api.c, "presign_get", lambda key, **_: "https://get/" + key)
    return p, s3


def call(method, path, body=None):
    event = {"requestContext": {"http": {"method": method},
                                "authorizer": {"jwt": {"claims": {"sub": "u1", "email": "u@example.com"}}}},
             "rawPath": "/api" + path, "body": json.dumps(body) if body is not None else None, "headers": {}}
    res = api.handler(event, None)
    return res["statusCode"], json.loads(res["body"])


def test_brief_is_saved_and_returned(project):
    status, body = call("PATCH", "/projects/abcdef123456", {"brief": "  Football highlights  "})
    assert status == 200 and body["brief"] == "Football highlights" and body["title"] == "T"
    assert call("PATCH", "/projects/abcdef123456", {"brief": "x" * 2000})[0] == 400
    assert call("PATCH", "/projects/abcdef123456", {})[0] == 400


def test_example_video_upload_replace_and_remove(project):
    p, s3 = project
    status, body = call("POST", "/projects/abcdef123456/reference",
                        {"filename": "style.mov", "contentType": "video/quicktime", "size": 1000})
    assert status == 200 and body["uploadUrl"].endswith(".mov")
    status, body = call("POST", "/projects/abcdef123456/reference/complete", {"duration": 12.5})
    assert status == 200 and body["reference"]["filename"] == "style.mov" and body["reference"]["duration"] == 12.5
    first = p["reference"]["key"]
    call("POST", "/projects/abcdef123456/reference", {"filename": "b.mp4", "contentType": "video/mp4"})
    call("POST", "/projects/abcdef123456/reference/complete")
    assert first in s3.deleted and p["reference"]["key"] != first
    status, body = call("DELETE", "/projects/abcdef123456/reference")
    assert status == 200 and body["reference"] is None


def test_example_must_be_a_video(project):
    status, body = call("POST", "/projects/abcdef123456/reference", {"filename": "a.png", "contentType": "image/png"})
    assert status == 400 and "video" in body["error"]


# ---- measuring an example video with real ffmpeg -----------------------------------------------

try:
    ffmpeg.exe()
    HAVE_FFMPEG = True
except ffmpeg.FfmpegError:
    HAVE_FFMPEG = False


@pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg not installed")
def test_cuts_and_timeline_of_a_real_video(tmp_path):
    parts = []
    for i, color in enumerate(["red", "blue", "green", "white"]):
        f = tmp_path / f"{i}.mp4"
        ffmpeg.run(["-f", "lavfi", "-i", f"color=c={color}:size=320x568:rate=30:duration=1.5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(f)])
        parts.append(f)
    lst = tmp_path / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    video = tmp_path / "ref.mp4"
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(video)])
    cuts = ffmpeg.scene_cuts(str(video))
    assert len(cuts) == 3 and all(abs(a - b) < 0.1 for a, b in zip(cuts, [1.5, 3.0, 4.5]))
    sheet = tmp_path / "sheet.jpg"
    every = ffmpeg.contact_sheet(str(video), 6.0, 8, str(sheet), landscape=False)
    assert sheet.stat().st_size > 0 and abs(every - 0.75) < 0.01


@pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg not installed")
def test_shot_renders_with_the_window_slid_right(tmp_path):
    from cutline import render
    src = tmp_path / "wide.mp4"
    # Left half black, right half white: a window slid to the right edge shows only white.
    ffmpeg.run(["-f", "lavfi", "-i", "color=c=black:size=1920x1080:rate=30:duration=1", "-vf",
                "drawbox=x=960:y=0:w=960:h=1080:color=white:t=fill", "-c:v", "libx264", "-preset",
                "ultrafast", "-pix_fmt", "yuv420p", str(src)])
    out = tmp_path / "shot.mov"
    seg = {"in": 0.0, "out": 0.8, "speed": 1.0, "cropX": 1.0, "transition": "cut",
           "zoom": {"from": 1.0, "to": 1.0, "x": 0.5, "y": 0.5}}
    render.render_segment(seg, str(src), False, str(out))
    raw = tmp_path / "f.gray"
    ffmpeg.run(["-i", str(out), "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "gray", str(raw)])
    assert raw.read_bytes()[0] > 200
