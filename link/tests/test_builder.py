import array
import wave

import pytest
from fake_resolve import Media, Project, Resolve
from helpers import job, segment, wav, word

from cutline_link.builder import Builder, open_project
from cutline_link.errors import LinkError


def build(resolve, data, tmp_path, sound=False, voice=False):
    clip = tmp_path / "c1.mov"
    clip.write_bytes(b"x")
    files = {"clips": {"c1": clip}, "sound": {"c1": wav(tmp_path / "s.wav", 60)} if sound else {},
             "voiceover": wav(tmp_path / "v.wav", 3) if voice else None}
    b = Builder(resolve, data, files)
    return b, b.build()


@pytest.mark.parametrize("inclusive", [False, True])
@pytest.mark.parametrize("fps", [23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0])
def test_forty_shots_without_gaps_or_drift(tmp_path, fps, inclusive):
    data = job([segment(i, start=1 + i, length=0.5 + (i * 7 % 13) / 9) for i in range(40)])
    b, out = build(Resolve(inclusive=inclusive, fps=fps), data, tmp_path)
    at, planned = 108000, 0.0
    for item, seg in zip(b.timeline.tracks[("video", 1)], data["edl"]["segments"]):
        assert item.start == at
        assert abs(item.source / fps - seg["in"]) < 0.09  # shows the right moment
        at += item.duration
        planned += seg["out"] - seg["in"]
        assert abs(at - 108000 - planned * 30) <= 2
    assert out["frames"] == at - 108000 and not out["warnings"]
    if fps in (30.0, 60.0):
        assert out["frames"] == round(planned * 30)
    sounds = b.timeline.tracks[("audio", 1)]
    assert len(sounds) == 40 and all(a.start + a.duration <= c.start for a, c in zip(sounds, sounds[1:]))


def test_shot_at_the_very_end_of_the_clip(tmp_path):
    _, out = build(Resolve(), job([segment(1, start=58.5, length=1.53)]), tmp_path)
    assert out["frames"] == 46


def test_sound_voiceover_and_effects(tmp_path):
    data = job([segment(1, sfx="whoosh"), segment(2, length=0.3, sfx="riser"), segment(3, sfx="whoosh"),
                segment(4, sfx="pop")])
    b, out = build(Resolve(), data, tmp_path, sound=True, voice=True)
    tracks = b.timeline.tracks
    assert all(i.media.path.endswith("s.wav") for i in tracks[("audio", 1)])
    assert tracks[("audio", 1)][0].source == 30
    assert (tracks[("audio", 2)][0].start, tracks[("audio", 2)][0].duration) == (108000, 90)
    effects = sorted((i.start - 108000, i.source, i.media.path.rsplit("/")[-1]) for (kind, n), t in tracks.items()
                     if kind == "audio" and n > 2 for i in t)
    # Shots start at 0, 51, 60 and 111. Peaks: whoosh 10 frames in, riser 28, pop 0.
    assert effects == [(0, 10, "whoosh.wav"), (23, 0, "riser.wav"), (50, 0, "whoosh.wav"), (111, 0, "pop.wav")]
    assert max(n for k, n in tracks if k == "audio") == 4
    assert all(i.start + i.duration <= 108000 + out["frames"] for t in tracks.values() for i in t)


def test_effects_follow_their_volume(tmp_path):
    def loudest(gain):
        data = job([segment(1, sfx="pop")])
        data["edl"]["audio"] = {"sfxGain": gain}
        b, _ = build(Resolve(), data, tmp_path)
        items = b.timeline.tracks.get(("audio", 3))
        if not items:
            return 0
        with wave.open(items[0].media.path, "rb") as f:
            return max(abs(v) for v in array.array("h", f.readframes(f.getnframes())))
    usual = loudest(0.7)
    assert loudest(0) == 0 and loudest(0.35) == pytest.approx(usual / 2, abs=2) and loudest(1.4) > usual


def test_super_scale_does_not_outlive_its_op(tmp_path):
    resolve, op = Resolve(), {"do": "project", "call": "SetSetting", "args": ["superScale", 2]}
    b, _ = build(resolve, job([segment(1)], ops=[op]), tmp_path)
    assert b.project.settings["superScale"] == 2
    b, _ = build(resolve, job([segment(1)]), tmp_path)
    assert b.project.settings["superScale"] == 1


def test_timelapse_with_and_without_speed(tmp_path):
    data = job([segment(1), segment(2, start=5, length=12, speed=8), segment(3)])
    b, out = build(Resolve(fast=True), data, tmp_path)
    fast = b.timeline.tracks[("video", 1)][1]
    assert fast.speed == 800 and fast.duration == 45 and out["warnings"] == [] and out["frames"] == 147
    assert len(b.timeline.tracks[("audio", 1)]) == 2  # silent

    b, out = build(Resolve(), data, tmp_path)
    assert out["frames"] == 147 and "timelapse" in out["warnings"][0]


def test_fusion_composition(tmp_path):
    data = job([segment(1, transition="dip"), segment(2, transition="whip")],
               [{"start": 0.2, "end": 3.0, "position": "middle", "words": [word("so", 0.2, 0.5), word("wow", 2, 2.4, True)]}],
               [{"do": "fusion", "shot": "s2", "tool": "Blur", "inputs": {"XBlurSize": 3}},
                {"do": "fusion", "shot": "all", "tool": "ofx.com.blackmagicdesign.resolvefx.vignette"},
                {"do": "fusion", "shot": "s1", "tool": "TextPlus", "keys": {"Size": [[0, 0.1], [1, 0.2]]}},
                {"do": "fusion", "shot": "s1", "tool": "Blur", "inputs": {"NoSuchThing": 1}},
                {"do": "fusion", "shot": "s1", "tool": "Glow"},
                {"do": "graph", "shot": "all", "call": "SetNodeEnabled", "args": [1, True]}])
    b, out = build(Resolve(), data, tmp_path)
    one, two = (i.comp for i in b.timeline.tracks[("video", 1)])
    ofx = "ofx.com.blackmagicdesign.resolvefx.vignette"
    # ops over the picture, captions on top; "whip" also touches the end of the first shot
    assert one.chain() == ["MediaOut", "Merge", "Merge", ofx, "BrightnessContrast", "DirectionalBlur", "Merge",
                           "Transform", "MediaIn"]
    assert two.chain() == ["MediaOut", "Merge", "Merge", ofx, "Blur", "BrightnessContrast", "DirectionalBlur", "Merge",
                           "Transform", "MediaIn"]
    assert [r["ok"] for r in out["ops"]] == [True, True, True, False, False, True]
    assert "NoSuchThing" in out["ops"][3]["error"]
    # Keys sit on the composition's own frames (it starts at 100), without the stray one at the playhead.
    size = one.all("Transform")[0].keys["Size"]
    assert sorted(size) == [100 + n for n in range(51)] and size[100] == 1.0
    assert one.all("BrightnessContrast")[0].values["Gain"] == 1.0  # the first shot never fades in
    so, wow = [t for t in two.all("TextPlus")]
    assert so.values["StyledText"] == "SO" and so.keys["End"][100] == 1.0
    assert so.keys["End"][100 + 38] == 1.0 and so.keys["End"][100 + 39] == 0.0
    assert wow.values["Style"] == "ExtraBold" and wow.keys["End"][108] == 0.0 and wow.keys["End"][109] == 1.0
    assert wow.values["Center"][2] < so.values["Center"][2] < 0.5  # y goes up


def test_a_rebuild_uses_the_same_project_and_media(tmp_path):
    resolve = Resolve()
    build(resolve, job([segment(1)]), tmp_path)
    b, _ = build(resolve, {**job([segment(1)]), "title": "New name"}, tmp_path)
    assert list(resolve.manager.saved) == ["Cutline My video p1"]
    assert [t.name for t in b.project.timelines] == ["v1", "v2"]
    assert len(b.pool.root.clips) == 1


def test_the_open_project_is_saved_or_left_alone():
    resolve = Resolve()
    manager = resolve.manager
    manager.current = Project(resolve, "Wedding")
    open_project(resolve, "x", "p1")
    assert "Wedding" in manager.saved

    manager.current, manager.can_save = Project(resolve, "Wedding"), False
    with pytest.raises(LinkError, match="could not be saved"):
        open_project(resolve, "x", "p1")
    assert manager.current.name == "Wedding"

    manager.current = Project(resolve, "Untitled Project")
    manager.current.pool.root.clips.append(Media("a", {}))
    with pytest.raises(LinkError, match="could not be saved"):
        open_project(resolve, "x", "p1")
    assert manager.current.name == "Untitled Project"


def test_unreadable_clip(tmp_path):
    resolve = Resolve()
    resolve.video = lambda name: {"FPS": "30", "Resolution": "1x1", "length": 0, "Frames": "0"}
    with pytest.raises(LinkError, match="shot 1"):
        build(resolve, job([segment(1)]), tmp_path)
