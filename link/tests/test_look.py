import pytest
from helpers import segment, word

from cutline_link import look


def test_forty_shots_do_not_drift():
    segments = [segment(i, length=1.71) for i in range(40)]
    ends = look.shot_ends(segments)
    for i, end in enumerate(ends):
        assert abs(end - 1.71 * (i + 1) * 30) <= 0.51
    assert all(b > a for a, b in zip(ends, ends[1:]))


def test_zoom_curves_and_joins():
    slow = look.zoom_values(51, 1.0, 1.12)
    assert (slow[0], slow[25], slow[-1]) == (1.0, pytest.approx(1.06), pytest.approx(1.12))
    punch = look.zoom_values(51, 1.0, 1.3)
    assert punch[25] > 1.2  # lands fast
    joined = look.zoom_values(51, 1.0, 1.0, "zoom", "zoom")
    assert joined[0] == pytest.approx(1.4) and joined[4] == 1.0 and joined[-1] == pytest.approx(1.4)
    assert look.dip_values(30, "dip", "dip")[:5] == [0, .25, .5, .75, 1]
    assert look.dip_values(30, "dip", "dip")[-4:] == [1, .75, .5, .25]
    assert [bool(v) for v in look.whip_values(10, "whip", "cut")] == [True] * 3 + [False] * 7


@pytest.mark.parametrize("size", [(1920, 1080), (1080, 1920), (3840, 2160), (720, 1600)])
@pytest.mark.parametrize("crop", [0, 0.3, 1])
def test_framing_matches_the_old_renderer(size, crop):
    """Where a point of the clip lands on screen, compared with scale + crop + zoompan."""
    (w, h), z, fx, fy = size, 1.3, 0.2, 0.7
    scale, centre = look.cover(w, h, crop)
    px, py = look.zoom_pivot(w, h, crop, fx, fy)
    for sx, sy in ((0.4, 0.5), (0.6, 0.2)):
        x = centre + (px + z * (sx - px) - 0.5) * w * scale / look.W
        y = 0.5 + (py + z * (sy - py) - 0.5) * h * scale / look.H
        ox = (sx * w * scale - (w * scale - look.W) * crop) / look.W
        oy = (sy * h * scale - (h * scale - look.H) / 2) / look.H
        assert x == pytest.approx(z * ox - (z - 1) * fx)
        assert y == pytest.approx(z * oy - (z - 1) * fy)


CAPTION = {"start": 0.5, "end": 2.5, "position": "middle",
           "words": [word("this is", 0.5, 0.8), word("really", 1.0, 1.4), word("big", 1.6, 2.0, True)]}


def test_caption_lines():
    small, big = look.caption_lines(CAPTION)
    assert (small["text"], big["text"]) == ("THIS IS REALLY", "BIG")
    assert small["steps"] == [(15, 7.5 / 14), (30, 1.0)] and big["steps"] == [(48, 1.0)]
    assert big["px"] == 140 and small["px"] == 48 and small["y"] < 0.548 < big["y"]


def test_a_caption_over_a_cut_is_split():
    first = look.shot_captions([CAPTION], 0, 40)
    second = look.shot_captions([CAPTION], 40, 60)
    assert [x["text"] for x in first] == ["THIS IS REALLY"]  # the big word comes after the cut
    assert first[0]["shown"][14] == 0 and first[0]["shown"][15] == 7.5 / 14 and first[0]["shown"][39] == 1
    assert [x["text"] for x in second] == ["THIS IS REALLY", "BIG"]
    assert second[0]["shown"][0] == 1 and second[1]["shown"][7:9] == [0, 1]
    assert second[0]["shown"][34:36] == [1, 0]  # gone at 2.5 s
    assert look.shot_captions([CAPTION], 100, 60) == []


def test_captions_stay_in_the_safe_area():
    long = {"start": 0, "end": 1, "position": "lower", "words": [word("w" * 9, 0, 1, i % 2 == 0) for i in range(12)]}
    lines = look.caption_lines(long)
    assert lines[0]["y"] > 0.12 and lines[-1]["y"] < 0.9


def test_op_keys_are_straight_lines():
    assert look.key_values([[0.1, 4], [0, 1]], 5) == pytest.approx([1, 2, 3, 4, 4])
