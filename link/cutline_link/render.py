"""Renders the timeline to a 1080x1920 H.264 file and waits for it."""
from __future__ import annotations

import time
from pathlib import Path

from . import look
from .errors import LinkError

STUCK_SECONDS = 15 * 60
FINISH_SECONDS = 30
FAILED = "DaVinci Resolve could not render the video. Restart Resolve, check that the disk is not full, then try again."
BUSY = "DaVinci Resolve is still busy with another render. Wait for it to finish, then try again."


def _wait_until_free(project, check, pause: float, seconds: float) -> None:
    """Rendering on top of the person's own render would mix the two up."""
    if not project.IsRenderingInProgress():
        return
    if str(project.GetName()).startswith("Cutline "):
        project.StopRendering()  # left over from a helper that was closed halfway
    end = time.monotonic() + seconds
    while project.IsRenderingInProgress():
        if time.monotonic() > end:
            raise LinkError(BUSY)
        check()
        time.sleep(pause)


def _prepare(project, folder: Path, start: int, frames: int) -> None:
    # Settings go on top of whatever the Deliver page holds (it may be "audio only"), so start from a known one.
    presets = [str(p) for p in project.GetRenderPresetList() or [] if isinstance(p, str)]
    base = next((p for p in presets if p.lower().replace(".", "").startswith("h264")), None)
    if base:
        project.LoadRenderPreset(base)
    if not project.SetCurrentRenderFormatAndCodec("mp4", "H264"):
        raise LinkError("DaVinci Resolve can't make MP4 videos on this computer. Update DaVinci Resolve Studio, "
                        "then try again.")
    project.SetCurrentRenderMode(1)  # one file, not one per shot
    if not project.SetRenderSettings({
            "SelectAllFrames": False, "MarkIn": start, "MarkOut": start + frames - 1,
            "TargetDir": str(folder), "CustomName": "video", "ExportVideo": True, "ExportAudio": True}):
        raise LinkError(FAILED)
    # One refused setting makes Resolve ignore the whole set, so the nice-to-haves go one by one.
    for name, value in (("FormatWidth", look.W), ("FormatHeight", look.H), ("FrameRate", float(look.FPS)),
                        ("VideoQuality", 16000), ("AudioCodec", "aac"), ("AudioSampleRate", 48000),
                        ("NetworkOptimization", True)):
        project.SetRenderSettings({name: value})


def render(project, timeline, folder: Path, start: int, frames: int, check=lambda: None,
           progress=lambda percent: None, pause: float = 1.0) -> Path:
    """`start`: the timeline frame number of the first frame. `folder` must be empty and private."""
    _wait_until_free(project, check, pause, STUCK_SECONDS)
    if not project.SetCurrentTimeline(timeline):
        raise LinkError(FAILED)
    _prepare(project, folder, start, frames)
    job = project.AddRenderJob()
    if not isinstance(job, str) or not job:
        raise LinkError(FAILED)
    try:
        check()
        project.StartRendering([job], False)  # its answer is not reliable; the status below is
        _wait(project, job, check, progress, pause)
    finally:
        # Also after a cancel: a running job blocks every later render.
        if project.IsRenderingInProgress():
            project.StopRendering()
            end = time.monotonic() + 30
            while project.IsRenderingInProgress() and time.monotonic() < end:
                time.sleep(min(pause, 0.5))
        project.DeleteRenderJob(job)
    # "Complete" is no proof: Resolve can say it and leave nothing behind.
    files = [f for f in folder.glob("*.mp4") if f.stat().st_size > 1000]
    if not files:
        raise LinkError(FAILED)
    return files[0]


def _wait(project, job: str, check, progress, pause: float) -> None:
    last, moved, idle = -1.0, time.monotonic(), 0
    while True:
        check()
        # JobStatus is a word in the person's own language, so only the numbers and Error count.
        status = project.GetRenderJobStatus(job) or {}
        percent = float(status.get("CompletionPercentage") or 0)
        if status.get("Error"):
            raise LinkError(FAILED)
        running = bool(project.IsRenderingInProgress())
        # At 100 the file still has to be closed. "Rendering" can also stay on for ever, so don't wait long.
        if percent >= 100 and (not running or time.monotonic() - moved > FINISH_SECONDS):
            progress(100)
            return
        if percent != last:
            last, moved = percent, time.monotonic()
            progress(percent)
        elif time.monotonic() - moved > STUCK_SECONDS:
            raise LinkError(FAILED)
        idle = 0 if running else idle + 1
        if idle >= 5:  # it never started, or someone stopped it in Resolve
            raise LinkError("The render was stopped in DaVinci Resolve before it finished. Try again.")
        time.sleep(pause)
