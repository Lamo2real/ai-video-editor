"""A strict stand-in for DaVinci Resolve. Unknown methods don't exist, wrong argument types raise, clips
occupy their track, and lengths are rounded the way Resolve does it."""
import math
import wave
from pathlib import Path


def need(value, *kinds):
    ok = isinstance(value, kinds) and not (isinstance(value, bool) and bool not in kinds)
    if not ok:
        raise TypeError(f"expected {kinds}, got {value!r}")
    return value


class Media:
    def __init__(self, path, props):
        self.path, self.props = path, {"File Path": path, **props}

    def GetClipProperty(self, name):
        return self.props.get(need(name, str), "")


class Folder:
    def __init__(self):
        self.clips = []

    def GetClipList(self):
        return list(self.clips)

    def GetSubFolderList(self):
        return []


class Input:
    def __init__(self, tool, name):
        self.tool, self.name = tool, name

    def GetConnectedOutput(self):
        source = self.tool.links.get(self.name)
        return Output(source) if source is not None else None


class Output:
    def __init__(self, tool):
        self.tool = tool

    def GetTool(self):
        return self.tool


class Spline:
    def __init__(self, keys):
        self.keys = keys

    def DeleteKeyFrames(self, time):
        self.keys.pop(time, None)


TOOLS = {
    "Transform": {"Input", "Size", "Pivot", "Center", "Angle"},
    "Merge": {"Background", "Foreground", "Size", "Center"},
    "Background": {"UseFrameFormatSettings", "Width", "Height", "TopLeftRed", "TopLeftAlpha"},
    "DirectionalBlur": {"Input", "Length", "Angle"},
    "BrightnessContrast": {"Input", "Contrast", "Saturation", "Gamma", "Gain"},
    "Blur": {"Input", "XBlurSize", "Filter"},
    "TextPlus": {"UseFrameFormatSettings", "Width", "Height", "StyledText", "Font", "Style", "Size", "Center", "End",
                 "HorizontalJustificationNew", "VerticalJustificationNew", "Red1", "Green1", "Blue1", "Enabled3",
                 "Opacity3"},
    "ofx.com.blackmagicdesign.resolvefx.vignette": {"Source"},
    "MediaIn": set(), "MediaOut": {"Input"},
}
PICTURES = {"Input", "Background", "Foreground", "Source"}


class Tool:
    def __init__(self, comp, kind):
        self.comp, self.kind, self.links, self.values, self.keys = comp, kind, {}, {}, {}

    def __getattr__(self, name):
        if name in TOOLS[self.__dict__["kind"]]:
            return Input(self, name)
        raise AttributeError(name)

    def GetInputList(self):
        class Named:
            def __init__(self, name):
                self.name = name

            def GetAttrs(self):
                return {"INPS_ID": self.name}
        return {i: Named(n) for i, n in enumerate(sorted(TOOLS[self.kind]), 1)}

    def GetAttrs(self):
        return {"TOOLS_RegID": self.kind}

    def GetInput(self, name):
        return self.values.get(name, 0)

    def ConnectInput(self, name, source):
        if name not in TOOLS[self.kind] & PICTURES:
            return False
        need(source, Tool)
        self.links[name] = source
        return True

    def AddModifier(self, name, kind):
        assert kind == "BezierSpline" and name in TOOLS[self.kind] - PICTURES
        self.keys[name] = {self.comp.CurrentTime: self.values.get(name, 0)}
        self.links[name] = Spline(self.keys[name])
        return True

    def SetInput(self, name, value, time=None):
        if name not in TOOLS[self.kind] - PICTURES:
            raise KeyError(f"{self.kind} has no {name}")
        if isinstance(value, dict):
            assert set(value) == {1, 2}
        else:
            need(value, int, float, str)
        if time is None:
            assert name not in self.keys
            self.values[name] = value
        else:
            self.keys[name][need(time, int, float)] = need(value, int, float)

    def Delete(self):
        self.comp.tools.remove(self)


class Comp:
    def __init__(self, item):
        self.CurrentTime = 0
        self.first = 100
        self.length = item.duration
        self.tools = [Tool(self, "MediaIn"), Tool(self, "MediaOut")]
        self.tools[1].links["Input"] = self.tools[0]

    def FindTool(self, name):
        return next((t for t in self.tools if t.kind + "1" == name), None)

    def GetAttrs(self):
        return {"COMPN_RenderStart": self.first, "COMPN_RenderEnd": self.first + self.length - 1}

    def SetActiveTool(self, tool):
        assert tool is None

    def AddTool(self, kind, x, y):
        need(x, int), need(y, int)
        if kind not in TOOLS:
            return None
        self.tools.append(Tool(self, need(kind, str)))
        return self.tools[-1]

    # for tests
    def chain(self):
        """The picture's way back from MediaOut to MediaIn, as tool kinds."""
        out, tool = [], self.tools[1]
        while tool is not None:
            out.append(tool.kind)
            for name in ("Input", "Source"):
                if name in tool.links:
                    tool = tool.links[name]
                    break
            else:
                back = tool.links.get("Background")
                tool = tool.links.get("Foreground") if back is None or back.kind == "Background" else back
        return out

    def all(self, kind):
        return [t for t in self.tools if t.kind == kind]


class Graph:
    def __init__(self):
        self.log = []

    def SetNodeEnabled(self, index, on):
        self.log.append((need(index, int), need(on, bool)))
        return True


class Item:
    def __init__(self, media, kind, start, duration, source, end):
        self.media, self.kind, self.start, self.duration = media, kind, start, duration
        self.source, self.end, self.comp, self.log = source, end, None, []

    def GetStart(self):
        return self.start

    def GetDuration(self):
        return self.duration

    def AddFusionComp(self):
        self.comp = Comp(self)
        return self.comp

    def GetNodeGraph(self):
        self.graph = getattr(self, "graph", None) or Graph()
        return self.graph

    def SetProperty(self, *args):
        self.log.append(("SetProperty", *args))
        return True

    def SetCDL(self, grade):
        assert all(isinstance(v, str) for v in need(grade, dict).values())
        self.log.append(("SetCDL", grade))
        return True

    def Stabilize(self):
        self.log.append(("Stabilize",))
        return True

    def SetVoiceIsolationState(self, state):
        assert self.kind == 2
        self.log.append(("SetVoiceIsolationState", state))
        return True


class FastItem(Item):
    """Resolve 21.1: speed can be set."""

    def SetSpeed(self, options):
        self.speed = need(options, dict)["Percentage"]
        assert options["RippleTimeline"] is False
        self.duration = int(self.duration * 100 / self.speed)
        return True


class Timeline:
    def __init__(self, resolve, name):
        self.resolve, self.name = resolve, name
        self.tracks = {("video", 1): [], ("audio", 1): []}
        self.names = {}

    def GetName(self):
        return self.name

    def GetStartFrame(self):
        return 108000

    def GetTrackCount(self, kind):
        return sum(k == kind for k, _ in self.tracks)

    def AddTrack(self, kind, sub):
        assert (kind, sub) == ("audio", "stereo")
        self.tracks[(kind, self.GetTrackCount(kind) + 1)] = []
        return True

    def SetTrackName(self, kind, index, name):
        if (kind, index) not in self.tracks:
            return False
        self.names[(kind, index)] = need(name, str)
        return True

    def DeleteClips(self, items, ripple):
        if self.resolve.page != "edit":
            return False
        for item in items:
            next(t for t in self.tracks.values() if item in t).remove(item)
        return True

    def GetItemListInTrack(self, kind, index):
        return list(self.tracks[(kind, index)])


class Pool:
    def __init__(self, project):
        self.project, self.root = project, Folder()

    def GetRootFolder(self):
        return self.root

    def SetCurrentFolder(self, folder):
        assert folder is self.root
        return True

    def ImportMedia(self, paths):
        out = []
        for path in paths:
            assert Path(path).is_file()
            if path.endswith(".wav"):
                with wave.open(path) as f:
                    props = {"length": f.getnframes() / f.getframerate()}
            else:
                props = self.project.resolve.video(Path(path).stem)
            out.append(Media(path, props))
        self.root.clips += out
        return out

    def CreateEmptyTimeline(self, name):
        if any(t.name == name for t in self.project.timelines):
            return None
        self.project.timelines.append(Timeline(self.project.resolve, need(name, str)))
        return self.project.timelines[-1]

    def AppendToTimeline(self, infos):
        out = []
        for info in infos:
            assert set(info) == {"mediaPoolItem", "startFrame", "endFrame", "mediaType", "trackIndex", "recordFrame"}
            media, resolve = info["mediaPoolItem"], self.project.resolve
            first, last, at = (need(info[k], int) for k in ("startFrame", "endFrame", "recordFrame"))
            fps = float(media.GetClipProperty("FPS") or 30)
            total = media.props["length"] * fps
            if resolve.inclusive:
                last += 1
            last = min(last, math.floor(total + 1e-6))
            duration = math.floor((last - first) * 30 / fps + 1e-9)
            kind = {1: "video", 2: "audio"}[info["mediaType"]]
            track = self.project.current.tracks[(kind, info["trackIndex"])]
            assert at >= 108000 and first >= 0
            if duration <= 0 or any(i.start < at + duration and at < i.start + i.duration for i in track):
                return []  # Resolve drops it without a word
            item = (FastItem if resolve.fast else Item)(media, info["mediaType"], at, duration, first, last)
            track.append(item)
            out.append(item)
        return out


class Project:
    def __init__(self, resolve, name):
        self.resolve, self.name = resolve, name
        self.settings = {"timelineResolutionWidth": "1920", "timelineResolutionHeight": "1080",
                         "timelineFrameRate": 24.0}
        self.timelines, self.current, self.pool = [], None, Pool(self)
        self.jobs, self.rendering, self.percent, self.render, self.formats = {}, None, 0, {}, None

    def GetName(self):
        return self.name

    def GetMediaPool(self):
        return self.pool

    def GetTimelineCount(self):
        return len(self.timelines)

    def GetTimelineByIndex(self, i):
        return self.timelines[i - 1]

    def SetCurrentTimeline(self, timeline):
        self.current = need(timeline, Timeline)
        return True

    def GetSetting(self, name):
        return self.settings[name]

    def SetSetting(self, name, value):
        if self.timelines and name.startswith("timeline"):
            return False
        self.settings[name] = value
        return True

    def GetRenderPresetList(self):
        return ["Audio Only", "H.264 Master"]

    def LoadRenderPreset(self, name):
        return name == "H.264 Master"

    def SetCurrentRenderFormatAndCodec(self, kind, codec):
        self.resolve.page = "deliver"
        return (kind, codec) == ("mp4", "H264")

    def SetCurrentRenderMode(self, mode):
        return mode == 1

    def SetRenderSettings(self, settings):
        self.render.update(settings)
        return True

    def AddRenderJob(self):
        self.jobs["job-1"] = dict(self.render)
        return "job-1"

    def StartRendering(self, jobs, interactive):
        assert jobs == ["job-1"] and interactive is False
        self.rendering, self.percent = "job-1", 0
        return True

    def IsRenderingInProgress(self):
        return self.rendering is not None

    def StopRendering(self):
        self.rendering = None

    def GetRenderJobStatus(self, job):
        if self.rendering and not self.resolve.slow:
            self.percent += 50
            if self.percent >= 100:
                Path(self.jobs[job]["TargetDir"], "video.mp4").write_bytes(b"v" * 5000)
                self.rendering = None
        return {"JobStatus": "Concluso", "CompletionPercentage": self.percent}

    def DeleteRenderJob(self, job):
        return self.jobs.pop(job, None) is not None


class Manager:
    def __init__(self, resolve):
        self.resolve = resolve
        self.saved = {}
        self.current = Project(resolve, "Untitled Project")
        self.can_save = True

    def GetCurrentProject(self):
        return self.current

    def SaveProject(self):
        assert self.current.name != "Untitled Project", "this call hangs in the real program"
        if self.can_save:
            self.saved[self.current.name] = self.current
        return self.can_save

    def GotoRootFolder(self):
        return True

    def GetProjectListInCurrentFolder(self):
        return list(self.saved)

    def LoadProject(self, name):
        self.current = self.saved[name]
        return self.current

    def CreateProject(self, name):
        if name in self.saved:
            return None
        self.current = Project(self.resolve, need(name, str))
        return self.current


class Fonts:
    def GetFontList(self):
        return {"Montserrat": {"Bold": "x", "ExtraBold": "y"}}


class FusionApp:
    FontManager = Fonts()


class Resolve:
    def __init__(self, product="DaVinci Resolve Studio", inclusive=False, fast=False, fps=30.0):
        self.product, self.inclusive, self.fast, self.fps = product, inclusive, fast, fps
        self.slow = False
        self.page = "media"
        self.manager = Manager(self)

    def video(self, name):
        return {"FPS": str(self.fps), "Resolution": "1920x1080", "length": 60.0,
                "Frames": str(int(60 * self.fps))}

    def GetProductName(self):
        return self.product

    def GetVersionString(self):
        return "21.0.4.5"

    def GetProjectManager(self):
        return self.manager

    def OpenPage(self, page):
        self.page = page
        return True

    def Fusion(self):
        return FusionApp()
