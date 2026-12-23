import copy

import pytest
from fake_resolve import Item

from cutline_link import ops


def item(call, *args, **more):
    return {"do": "item", "shot": "all", "call": call, "args": list(args), **more}


def fusion(tool="Blur", **more):
    return {"do": "fusion", "shot": "all", "tool": tool, **more}


GOOD = [
    item("SetProperty", "ZoomX", 1.2), item("SetProperty", {"Pan": 10, "FlipX": True}), item("Stabilize"),
    item("SetCDL", {"NodeIndex": 1, "Slope": [1.1, 1, 0.9], "Saturation": 1.2}),
    item("SetFades", {"FadeIn": 5}), item("AddMarker", 3, "Blue", "Idea", "and/or 24/7", 1),
    item("AddTransition", {"type": "Cross Dissolve", "category": "simple", "position": "start", "alignment": "center"}),
    {"do": "graph", "shot": "s1", "call": "SetNodeEnabled", "args": [1, False]},
    {"do": "timeline", "call": "SetTrackName", "args": ["audio", 1, "Talk"]},
    {"do": "project", "call": "SetSetting", "args": ["superScale", 2]},
    fusion(inputs={"XBlurSize": 4, "Filter": "Fast Gaussian"}, keys={"XBlurSize": [[0, 0], [0.5, 8]]}),
    fusion("TextPlus", inputs={"StyledText": "SALE\n50% off...", "Center": [0.5, 0.8], "Font": "Open Sans"}),
]

BAD = [
    None, 7, [], {}, {"do": ["item"]}, {"do": "resolve", "call": "Quit", "args": []},
    # methods that reach files, code, other projects or the program
    item("Execute", "os.exit()"), item("ImportFusionComp", "/tmp/x.comp"), item("ExportLUT", 1, "/tmp/x"),
    item("__class__"), item("GetMediaPoolItem"), item("SetSpeed", {"Percentage": 1}), item("SetProperty.__call__"),
    {"do": "graph", "shot": "all", "call": "SetLUT", "args": [1, "/etc/passwd"]},
    {"do": "timeline", "call": "Export", "args": ["/tmp/a", 1]},
    {"do": "timeline", "call": "DeleteClips", "args": [[]]},
    {"do": "project", "call": "SetRenderSettings", "args": [{"TargetDir": "/"}]},
    {"do": "project", "call": "SetSetting", "args": ["timelineFrameRate", "24"]},
    {"do": "project", "call": "SetName", "args": ["x"]},
    # arguments
    item("AddMarker", 0, "Blue", "/etc/passwd", "", 1), item("AddMarker", 0, "Blue", "", "C:\\x", 1),
    item("AddMarker", 0, "Blue", "", "file://x", 1), item("AddMarker", 0, "Blue", "=1+1", "", 1),
    item("AddMarker", 0, "Blue", "../../x", "", 1), item("AddMarker", 0, "Blue", "x" * 201, "", 1),
    item("AddMarker", 0, "Blue", "a\0b", "", 1), item("AddMarker", 0.5, "Blue", "", "", 1),
    item("SetProperty", "ZoomX", 1e9), item("SetProperty", "ZoomX", float("nan")), item("SetProperty", "ZoomX", 10**400),
    item("SetProperty", "ZoomX", True), item("SetProperty", "ZoomX", "2"), item("SetProperty", "ZoomX", {"a": {}}),
    item("SetProperty", "Path", 1), item("SetProperty", {"ZoomX": [1]}), item("SetProperty"),
    item("SetCDL", {"Slope": "1 1"}), item("SetCDL", {"Slope": "nan 1 1"}), item("SetCDL", {"Evil": 1}),
    item("Stabilize", 1), item("Stabilize", *range(9)), item("Stabilize", extra="x"),
    {**item("Stabilize"), "args": {"a": 1}}, {**item("Stabilize"), "shot": None},
    item("AddTransition", {"type": "x", "category": "ofx", "position": "start", "alignment": "left"}),
    {"do": "timeline", "call": "SetTrackEnable", "args": ["video", 1, False]},
    item("AddMarker", 0, "Blue", "x" * 100, "y" * 3000, 1),
    # Fusion
    *[fusion(t) for t in ("Loader", "Saver", "RunCommand", "Custom", "CustomTool", "Fuse.x", "blur", "", None, 3)],
    *[fusion(inputs={n: 1}) for n in ("FrameRenderScript", "StartRenderScripts", "EndRenderScript", "Expression",
                                      "BTNCS_Execute", "Filename", "LUTFile", "Width", "Input", "a b", "x=1", "", "é")],
    *[fusion(inputs={"XBlurSize": v}) for v in ("time*2", "=1", ":print(1)", None, True, 1e9, 500, [1], [1, 2, 3],
                                                [1, "a"], {"x": 1}, float("inf"))],
    fusion("TextPlus", inputs={"StyledText": "=Text1.Size"}), fusion("TextPlus", inputs={"StyledText": "/etc/hosts"}),
    fusion("TextPlus", inputs={"Font": "a(b)"}), fusion(inputs=[1]), fusion(keys={"XBlurSize": [[0, "a"]]}),
    fusion(keys={"XBlurSize": [[-1, 1]]}), fusion(keys={"XBlurSize": []}), fusion(keys={"XBlurSize": [0, 1]}),
    fusion(call="Execute"),
]


@pytest.mark.parametrize("op", GOOD, ids=str)
def test_good_ops_pass(op):
    before = copy.deepcopy(op)
    assert ops.check(op)
    assert op == before


@pytest.mark.parametrize("op", BAD, ids=lambda op: str(op)[:70])
def test_attacks_are_refused(op):
    with pytest.raises(ops.Refused):
        ops.check(op)
    result = ops.Runner([op]).results()
    assert result[0]["ok"] is False and result[0]["error"].startswith("Not allowed")


def test_every_allowed_method_checks_its_arguments():
    for kind in ("item", "graph", "timeline", "project"):
        assert set(ops.ALLOWLIST[kind]) == set(ops.METHODS[kind])


def test_running_reports_each_op_and_never_raises():
    class Broken(Item):
        def SetProperty(self, *args):
            raise RuntimeError("secret detail")

    good, broken = Item(None, 1, 0, 30, 0, 30), Broken(None, 1, 0, 30, 0, 30)
    shots = [{"id": "s1", "item": good, "sound": None}, {"id": "s2", "item": broken, "sound": None}]
    runner = ops.Runner([item("SetProperty", "ZoomX", 2), item("SmartReframe"), {**item("Stabilize"), "shot": "gone"},
                         item("SetVoiceIsolationState", {"isEnabled": True, "amount": 50}), item("Stabilize")])
    runner.rest(None, None, shots)
    results = runner.results()
    assert [r["ok"] for r in results] == [False, False, True, False, True]
    assert "secret" not in results[0]["error"] and "does not have SmartReframe" in results[1]["error"]
    assert good.log == [("SetProperty", "ZoomX", 2), ("Stabilize",)]
    assert "no sound" in results[3]["error"]


def test_only_sixty_ops():
    results = ops.Runner([item("Stabilize")] * 61).results()
    assert [r["ok"] for r in results] == [True] * 60 + [False]
