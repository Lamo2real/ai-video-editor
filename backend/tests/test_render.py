"""End-to-end render with real ffmpeg on synthetic clips (skipped when ffmpeg is unavailable)."""
import os

import pytest

from cutline import ffmpeg
from cutline.edl import build_captions, empty, normalize
from cutline.render import render

try:
    ffmpeg.exe()
    HAVE_FFMPEG = True
except ffmpeg.FfmpegError:
    HAVE_FFMPEG = False

pytestmark = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg not installed")


def make_clip(path, seconds, size, audio=True):
    args = ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30:duration={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}"]
    ffmpeg.run([*args, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                *(["-c:a", "aac"] if audio else []), "-shortest", path])


def test_full_render(tmp_path):
    a, b, vo = tmp_path / "a.mp4", tmp_path / "b.mov", tmp_path / "vo.webm"
    make_clip(str(a), 4, "1920x1080")                 # landscape with sound
    make_clip(str(b), 3, "1080x1920", audio=False)    # vertical, silent B-roll
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=4", "-c:a", "libopus", str(vo)])
    edl = normalize({**empty(), "segments": [
        {"clipId": "a", "in": 0.2, "out": 1.9, "zoom": {"from": 1, "to": 1.1, "x": 0.5, "y": 0.4}},
        {"clipId": "b", "in": 0.5, "out": 2.2, "zoom": {"from": 1, "to": 1.3, "x": 0.5, "y": 0.5}, "sfx": "whoosh"},
        {"clipId": "a", "in": 2.0, "out": 3.5, "sfx": "pop"},
    ]}, {"a": 4.0, "b": 3.0})
    words = [{"text": t, "start": s, "end": s + 0.3, "clipId": "a"}
             for t, s in [("these", 0.3), ("are", 0.7), ("essential", 1.1), ("soft", 2.1), ("lighting", 2.5)]]
    edl["captions"] = build_captions(edl["segments"], words, {"essential", "lighting"})
    out = tmp_path / "final.mp4"
    res = render(edl, {"a": {"path": str(a), "hasAudio": True}, "b": {"path": str(b), "hasAudio": False}},
                 str(tmp_path), str(out), voiceover=str(vo))
    info = ffmpeg.probe(str(out))
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["hasAudio"]
    assert info["duration"] == pytest.approx(res["duration"], abs=0.15)
    assert os.path.getsize(res["poster"]) > 1000


def test_timelapse_and_transitions_render(tmp_path):
    a, long_take = tmp_path / "a.mp4", tmp_path / "setup.mp4"
    make_clip(str(a), 4, "1080x1920")
    make_clip(str(long_take), 14, "1920x1080")
    edl = normalize({**empty(), "segments": [
        {"clipId": "a", "in": 0.2, "out": 1.8},
        {"clipId": "t", "in": 0.5, "out": 12.5, "speed": 8, "transition": "whip", "sfx": "whoosh",
         "zoom": {"from": 1.0, "to": 1.06, "x": 0.5, "y": 0.5}},
        {"clipId": "a", "in": 2.0, "out": 3.4, "transition": "zoom"},
        {"clipId": "a", "in": 3.4, "out": 3.9, "transition": "dip"},
    ]}, {"a": 4.0, "t": 14.0})
    assert edl["segments"][1]["speed"] == 8 and edl["segments"][1]["out"] == 12.5
    out = tmp_path / "final.mp4"
    res = render(edl, {"a": {"path": str(a), "hasAudio": True}, "t": {"path": str(long_take), "hasAudio": True}},
                 str(tmp_path), str(out))
    assert res["duration"] == pytest.approx(1.6 + 1.5 + 1.4 + 0.5, abs=0.01)
    assert ffmpeg.probe(str(out))["duration"] == pytest.approx(res["duration"], abs=0.15)
