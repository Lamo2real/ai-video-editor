"""Builds a Cutline edit as a new timeline in the video's own DaVinci Resolve project.

Facts about Resolve this relies on (from its scripting README and other people's measurements):
- startFrame/endFrame count the clip's own frames; recordFrame counts from the timeline's start frame.
- endFrame is the first frame NOT used. We don't trust that blindly: every placed clip is measured.
- A clip placed over another one is dropped without an error, so shots go one after the other.
- With mixed frame rates some lengths can't be hit exactly. The next shot then starts where this one
  really ended and makes up the difference, so there are no gaps and nothing drifts.
"""
from __future__ import annotations

import math
import re
import wave
from pathlib import Path

from . import config, look, ops
from .errors import LinkError
from .fusion import Composition, installed_fonts, pick_fonts, source_size
from .resolve_app import has

VIDEO, AUDIO = 1, 2
SFX_PEAK = {"whoosh": 0.32, "pop": 0.0, "riser": 0.95}  # the moment that lands on the cut, in seconds
UNTITLED = "Untitled Project"
CANT_SAVE = ("The project that is open in DaVinci Resolve could not be saved, so Cutline left it alone. "
             "Save it in Resolve, then try again.")
SETTINGS = {"timelineResolutionWidth": str(look.W), "timelineResolutionHeight": str(look.H),
            "timelineFrameRate": str(look.FPS)}


def project_name(title: str, project_id: str) -> str:
    clean = " ".join(re.sub(r"[^\w .,!&()'-]", " ", title or "").split())[:60].strip(" .")
    return f"Cutline {clean or 'video'} {project_id}"


def _number(value) -> float | None:
    try:
        v = float(str(value).split()[0])
    except (ValueError, IndexError):
        return None
    return v if math.isfinite(v) and v > 0 else None


def _is_empty(project) -> bool:
    root = project.GetMediaPool().GetRootFolder()
    return not project.GetTimelineCount() and not root.GetClipList() and not root.GetSubFolderList()


def open_project(resolve, title: str, project_id: str):
    """The video's own project, made on first use. Whatever was open is saved first, or left alone."""
    manager = resolve.GetProjectManager()
    current = manager.GetCurrentProject()

    def ours(name) -> bool:
        return str(name).startswith("Cutline ") and str(name).endswith(" " + project_id)

    if current is not None:
        name = current.GetName()
        if name == UNTITLED:
            # Resolve can't save this one from a script. Leaving it would lose what is in it.
            if not _is_empty(current):
                raise LinkError(CANT_SAVE)
        elif not manager.SaveProject():
            raise LinkError(CANT_SAVE)
        if ours(name):
            project = current
        else:
            current = None
    if current is None:
        manager.GotoRootFolder()
        # Found by its id: the person may have renamed the video since.
        name = next((n for n in manager.GetProjectListInCurrentFolder() or [] if ours(n)), None)
        project = manager.LoadProject(name) if name else manager.CreateProject(project_name(title, project_id))
        if project is None or not ours(project.GetName()):
            raise LinkError("DaVinci Resolve could not open the project for this video. "
                            "Close any open message in Resolve, then try again.")
    # Size and speed can only be set while the project has no timelines, so before the first one.
    for key, value in SETTINGS.items():
        if _number(project.GetSetting(key)) != float(value):
            project.SetSetting(key, value)
        if _number(project.GetSetting(key)) != float(value):
            raise LinkError(f'DaVinci Resolve did not accept the video size or frame rate for the project '
                            f'"{project.GetName()}". Delete that project in Resolve, then try again.')
    # The one project setting an op may change. The project is reused, so an op that is gone must not live on.
    project.SetSetting("superScale", 1)
    if not manager.SaveProject():
        raise LinkError("DaVinci Resolve could not save the project for this video. "
                        "Check that the disk is not full, then try again.")
    return project


class Builder:
    def __init__(self, resolve, job: dict, files: dict, check=lambda: None, progress=lambda percent: None):
        """files: {"clips": {id: path}, "sound": {id: path}, "voiceover": path or None}."""
        self.resolve, self.job, self.files = resolve, job, files
        self.check, self.progress = check, progress
        self.warnings: list[str] = []
        self.shots: list[dict] = []
        self.media: dict[str, object] = {}
        self.end_shift: dict[float, int] = {}  # clip fps -> correction to endFrame this Resolve needed

    # --- media ---

    def _import(self, path: Path):
        """Each file once per project, also across rebuilds."""
        key = str(path)
        if key not in self.media:
            for item in self.pool.GetRootFolder().GetClipList() or []:
                known = item.GetClipProperty("File Path")
                if known:
                    self.media.setdefault(str(known), item)
        if key not in self.media:
            self.pool.SetCurrentFolder(self.pool.GetRootFolder())
            found = self.pool.ImportMedia([key]) or []
            if not found or found[0] is None:
                raise LinkError("DaVinci Resolve could not read one of the clips. Convert it to a normal MP4 or MOV "
                                "video, then add it again.")
            self.media[key] = found[0]
        return self.media[key]

    @staticmethod
    def _fps(media) -> float:
        return _number(media.GetClipProperty("FPS")) or float(look.FPS)  # sound files have no rate of their own

    # --- placing ---

    def _append(self, media, track: int, kind: int, record: int, start: int, end: int):
        """The new timeline item, or None when Resolve did not put it where we asked."""
        items = self.pool.AppendToTimeline([{
            "mediaPoolItem": media, "startFrame": start, "endFrame": end, "mediaType": kind,
            "trackIndex": track, "recordFrame": self.origin + record}]) or []
        item = items[0] if items else None
        if item is None:
            return None
        if int(item.GetStart()) != self.origin + record or item.GetDuration() <= 0:
            self._remove(item)
            return None
        return item

    def _remove(self, item) -> None:
        # Deleting only works on the Edit page, and the first try can fail for no reason.
        if not self.timeline.DeleteClips([item], False):
            self.resolve.OpenPage("edit")
            if not self.timeline.DeleteClips([item], False):
                raise LinkError("DaVinci Resolve did not let Cutline change the timeline. "
                                "Close any open message in Resolve, then try again.")

    def place(self, media, track: int, kind: int, record: int, frames: int, source: float, longer: bool = True):
        """Put `frames` timeline frames of a clip, from `source` seconds, at `record`. Returns the item, as
        close to that length as Resolve can get (never longer unless `longer`), or None."""
        fps = self._fps(media)
        need = frames * fps / look.FPS
        start = max(0, round(source * fps))
        # A sound file has no resolution, and its "Frames" need not be video frames.
        total = _number(media.GetClipProperty("Frames")) if media.GetClipProperty("Resolution") else None
        if total and start + need > total:  # the shot ends at the very end of the clip: start a hair earlier
            start = max(0, math.floor(total - need))
        guess = start + max(1, math.ceil(need - 1e-6))
        end = guess + self.end_shift.get(fps, 0)
        tried: dict[int, int] = {}
        item = None
        for _ in range(6):
            item = self._append(media, track, kind, record, start, end)
            got = int(item.GetDuration()) if item is not None else 0
            tried[end] = got
            if got == frames:
                if abs(end - guess) <= 1:
                    self.end_shift[fps] = end - guess
                return item
            if item is not None:
                self._remove(item)
            step = (frames - got) * fps / look.FPS
            end = max(start + 1, end + (math.ceil(step) if step > 0 else math.floor(step)))
            if end in tried:
                break
        usable = {e: d for e, d in tried.items() if d > 0 and (longer or d <= frames)}
        if not usable:
            return None
        end = min(usable, key=lambda e: abs(usable[e] - frames))
        return self._append(media, track, kind, record, start, end)

    def _place_fast(self, media, record: int, frames: int, seg: dict):
        """A timelapse. Resolve 21.1 and newer can change a clip's speed; the result is measured, because
        the clip may get shorter (then the whole stretch goes in first) or keep its length."""
        speed = look.speed_of(seg)
        whole = max(frames + 1, round((seg["out"] - seg["in"]) * look.FPS))
        for length in (whole, frames):
            item = self.place(media, 1, VIDEO, record, length, seg["in"])
            if item is None:
                continue
            if not has(item, "SetSpeed"):
                self._remove(item)
                break
            if item.SetSpeed({"Percentage": speed * 100, "RippleTimeline": False}) \
                    and int(item.GetStart()) == self.origin + record and abs(int(item.GetDuration()) - frames) <= 1:
                return item
            self._remove(item)
        self.warnings.append("A timelapse plays at normal speed: speeding clips up needs DaVinci Resolve "
                             "Studio 21.1 or newer.")
        return self.place(media, 1, VIDEO, record, frames, seg["in"])

    # --- the timeline ---

    def _new_timeline(self) -> None:
        names = {self.project.GetTimelineByIndex(i).GetName()
                 for i in range(1, int(self.project.GetTimelineCount() or 0) + 1)}
        n = len(names) + 1
        while f"v{n}" in names:
            n += 1
        self.pool.SetCurrentFolder(self.pool.GetRootFolder())
        self.timeline = self.pool.CreateEmptyTimeline(f"v{n}")
        if self.timeline is None or not self.project.SetCurrentTimeline(self.timeline):
            raise LinkError("DaVinci Resolve could not make a new timeline. Restart Resolve, then try again.")
        self.origin = int(self.timeline.GetStartFrame())
        self.resolve.OpenPage("edit")
        self._need_audio_tracks(2)
        self.timeline.SetTrackName("video", 1, "Shots")
        self.timeline.SetTrackName("audio", 1, "Clip sound")
        self.timeline.SetTrackName("audio", 2, "Voiceover")

    def _need_audio_tracks(self, count: int) -> None:
        for n in range(int(self.timeline.GetTrackCount("audio")), count):
            if not self.timeline.AddTrack("audio", "stereo"):
                raise LinkError("DaVinci Resolve could not add a sound track. Restart Resolve, then try again.")
            if n >= 2:
                self.timeline.SetTrackName("audio", n + 1, f"Effects {n - 1}")

    def _place_shots(self) -> None:
        segments = self.job["edl"]["segments"]
        ends = look.shot_ends(segments)
        clips = {c["id"]: c for c in self.job["clips"]}
        at = 0       # where the last shot really ended
        planned = 0  # where it should have ended
        for i, seg in enumerate(segments):
            self.check()
            clip = clips.get(seg["clipId"])
            if clip is None:
                raise LinkError("The edit uses a clip that was removed. Open the edit, remove that shot, "
                                "then try again.")
            media = self._import(self.files["clips"][clip["id"]])
            frames = max(1, ends[i] - at)
            speed = look.speed_of(seg)
            if speed > 1:
                item = self._place_fast(media, at, frames, seg)
            else:
                source = max(0.0, seg["in"] + (at - planned) / look.FPS)
                item = self.place(media, 1, VIDEO, at, frames, source)
            if item is None:
                raise LinkError(f"DaVinci Resolve could not put shot {i + 1} on the timeline. The clip may use a "
                                "format it can't read. Convert it to a normal MP4 or MOV video, then add it again.")
            got = int(item.GetDuration())
            if abs(got - frames) > 2:
                self.warnings.append(f"Shot {i + 1} is {abs(got - frames) / look.FPS:.1f} s "
                                     f"{'shorter' if got < frames else 'longer'} than planned.")
            sound = None
            path = self.files["sound"].get(clip["id"])
            if speed == 1 and (path or clip.get("hasAudio")):
                sound = self.place(self._import(path) if path else media, 1, AUDIO, at, got, source, longer=False)
                if sound is None:
                    self.warnings.append(f"The sound of shot {i + 1} could not be added.")
            self.shots.append({"id": seg["id"], "seg": seg, "clip": clip, "media": media,
                               "item": item, "sound": sound, "start": at, "frames": got})
            at += got
            planned = ends[i]
            self.progress(5 + 35 * (i + 1) / len(segments))
        self.total = at

    def _place_voiceover(self) -> None:
        path = self.files.get("voiceover")
        if not path:
            return
        length = _wav_frames(path)
        frames = min(self.total, length) if length else self.total
        if self.place(self._import(path), 2, AUDIO, 0, frames, 0.0, longer=False) is None:
            raise LinkError("DaVinci Resolve could not add the voiceover. Record it again, then try again.")

    def _place_effects(self) -> None:
        """Each sound's peak lands on its shot's first frame. Overlapping sounds go on separate tracks."""
        gain = (self.job["edl"].get("audio") or {}).get("sfxGain", config.BUNDLED_GAIN)
        if gain <= 0:
            return
        busy: list[int] = []  # the end frame of the last sound on tracks 3, 4, ...
        for i, shot in enumerate(self.shots):
            name = shot["seg"].get("sfx")
            if name not in SFX_PEAK:
                continue
            path = config.effect(name, gain)
            record = shot["start"] - round(SFX_PEAK[name] * look.FPS)
            skip = max(0, -record)  # the first shot: the sound is already running when the video starts
            record = max(0, record)
            frames = min(_wav_frames(path) - skip, self.total - record)
            if frames < 1:
                continue
            track = next((n for n, end in enumerate(busy) if end <= record), len(busy))
            if track == len(busy):
                busy.append(0)
                self._need_audio_tracks(3 + track)
            item = self.place(self._import(path), 3 + track, AUDIO, record, frames, skip / look.FPS, longer=False)
            if item is None:
                self.warnings.append(f"The {name} sound at shot {i + 1} could not be added.")
            else:
                busy[track] = record + int(item.GetDuration())

    def _compose(self, runner: ops.Runner) -> None:
        fonts = pick_fonts(installed_fonts(self.resolve))
        captions = self.job["edl"].get("captions") or []
        joins = [s["seg"].get("transition") or "cut" for s in self.shots] + ["cut"]
        joins[0] = "cut"
        for i, shot in enumerate(self.shots):
            self.check()
            raw = shot["item"].AddFusionComp()
            if raw is None:
                raise LinkError("DaVinci Resolve could not add effects to a shot. Restart Resolve, then try again.")
            c = Composition(raw, shot["frames"])
            c.frame_shot(shot["seg"], source_size(c.media_in, shot["clip"], shot["media"]), joins[i], joins[i + 1])
            runner.fusion(c, shot["id"])
            c.captions(look.shot_captions(captions, shot["start"], shot["frames"]), fonts)
            c.finish()
            self.progress(40 + 45 * (i + 1) / len(self.shots))

    def build(self) -> dict:
        """{"timeline", "project", "start", "frames", "warnings", "ops"}; start and frames say what to render."""
        self.check()
        self.project = open_project(self.resolve, self.job.get("title") or "", self.job["projectId"])
        self.pool = self.project.GetMediaPool()
        if not self.job["edl"]["segments"]:
            raise LinkError("This edit has no shots. Add a shot, then try again.")
        self._new_timeline()
        self.progress(5)
        self._place_shots()
        self._place_voiceover()
        self._place_effects()
        runner = ops.Runner(self.job.get("ops"))
        self._compose(runner)
        runner.rest(self.project, self.timeline, self.shots, self.check)
        self.check()
        saved = self.resolve.GetProjectManager().SaveProject()
        # Clips whose placement went wrong inside Resolve can vanish when it saves.
        if not saved or len(self.timeline.GetItemListInTrack("video", 1) or []) < len(self.shots):
            raise LinkError("DaVinci Resolve lost part of the edit while saving. Restart Resolve, then try again.")
        self.progress(100)
        return {"project": self.project, "timeline": self.timeline, "start": self.origin, "frames": self.total,
                "warnings": list(dict.fromkeys(self.warnings)), "ops": runner.results()}


def _wav_frames(path: Path) -> int:
    """Length in whole video frames, or 0 when Python can't read the header (Resolve often still can)."""
    try:
        with wave.open(str(path), "rb") as f:
            return int(f.getnframes() / f.getframerate() * look.FPS + 1e-6)
    except (wave.Error, OSError, EOFError, ZeroDivisionError):
        return 0
