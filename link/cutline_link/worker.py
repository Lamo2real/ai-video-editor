"""The helper's main loop: ask for work, make the video, send it back.

All Resolve calls stay on this one thread. A second thread only tells the cloud we are still busy, because
a download, a save or a stabilize can take far longer than the job's 180 s lease.
"""
from __future__ import annotations

import logging
import shutil
import tempfile
import threading
import time
import traceback
from pathlib import Path

from . import __version__, config
from .builder import Builder
from .errors import Cancelled, CloudError, LinkError, Offline, Unauthorized
from .render import render

log = logging.getLogger("cutline")
SILENT_SECONDS = 45 * 60  # no sign of life from the work itself: let the lease run out


class Lease:
    """Keeps the job ours, reports progress, and hears about cancelling."""

    def __init__(self, cloud, job_id: str, every: float = 10):
        self.cloud, self.job_id, self.every = cloud, job_id, every
        self.step, self.percent = "opening", 0
        self.cancelled = self.unauthorized = False
        self.alive = time.monotonic()
        self.wake, self.stopped = threading.Event(), threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stopped.set()
        self.wake.set()
        self.thread.join(35)  # so a late progress call can't arrive after "done"

    def _run(self):
        while not self.stopped.is_set():
            if time.monotonic() - self.alive < SILENT_SECONDS:
                self._send()
            self.wake.wait(self.every)
            self.wake.clear()

    def _send(self):
        try:
            answer = self.cloud.post(f"jobs/{self.job_id}/progress",
                                     {"step": self.step, "percent": int(self.percent)})
            self.cancelled = self.cancelled or bool(answer.get("cancelled"))
        except Unauthorized:
            self.unauthorized = True
        except CloudError:  # the job is gone, or was given to someone else
            self.cancelled = True
        except Offline:
            pass  # the work goes on; the next tick tries again

    def to(self, step: str) -> None:
        self.step, self.percent = step, 0
        log.info("Step: %s", step)
        self.wake.set()
        self.check()

    def progress(self, percent: float) -> None:
        self.percent = max(0, min(100, percent))
        self.check()

    def check(self) -> None:
        """Called all through the work. Stops it when the job was cancelled."""
        self.alive = time.monotonic()
        if self.unauthorized:
            raise Unauthorized()
        if self.cancelled:
            raise Cancelled()


class Worker:
    def __init__(self, cloud, app, every: float = 10, pause: float = 1.0):
        """every: seconds between progress calls. pause: seconds between looks at a render."""
        self.cloud, self.app, self.every, self.pause = cloud, app, every, pause
        self.stop = threading.Event()

    def run(self) -> None:
        """Until stopped, or until the cloud no longer knows us (Unauthorized)."""
        config.install_fonts()
        config.prune()
        for left in config.cache().glob("render-*"):  # from a helper that was killed halfway
            shutil.rmtree(left, ignore_errors=True)
        wait = 0.0
        while not self.stop.wait(wait):
            try:
                answer = self.cloud.post("next", {"version": __version__, "resolve": self.app.state()})
                job = answer.get("job")
                wait = min(60.0, max(0.0 if job else 0.05, float(answer.get("pollSeconds") or 10)))
                if job:
                    self.do(job)
                    wait = 0.0
            except (Offline, CloudError) as e:
                wait = min(60.0, max(5.0 * self.pause, wait * 2))
                log.warning("Cutline can't be reached, trying again in %.0f s: %s", wait, e)

    def do(self, job: dict) -> None:
        """One job, start to finish. Every problem ends as a sentence for the person."""
        job_id = config.safe_name(job["id"], "job id")
        log.info("Job %s started", job_id)
        problem = None
        try:
            with Lease(self.cloud, job_id, self.every) as lease:
                result = self._make(job, lease)
        except Cancelled:
            log.info("Job %s cancelled", job_id)
            return
        except Unauthorized:
            raise
        except LinkError as e:
            problem = str(e)
        except Offline as e:
            log.warning("Job %s: %s", job_id, e)
            problem = "The internet connection was lost while moving the video. Check it, then try again."
        except CloudError as e:
            log.warning("Job %s: refused (%s)", job_id, e.status)
            problem = "The clips could not be downloaded or the video could not be sent. Try again."
        except OSError as e:
            log.error("Job %s: %s (%s)", job_id, type(e).__name__, e.errno)
            problem = "This computer could not write the video's files. Free up some disk space, then try again."
        except Exception as e:
            # Only where it broke: the message itself could hold a signed link.
            log.error("Job %s: %s\n%s", job_id, type(e).__name__, "".join(traceback.format_tb(e.__traceback__)))
            problem = "DaVinci Resolve stopped answering while editing. Restart Resolve, then try again."
        try:
            if problem:
                log.warning("Job %s failed: %s", job_id, problem)
                self.cloud.post(f"jobs/{job_id}/failed", {"error": problem}, tries=6)
            else:
                self.cloud.post(f"jobs/{job_id}/done", result, tries=8)
                log.info("Job %s done", job_id)
        except CloudError as e:
            log.warning("Job %s: the cloud no longer wants the result (%s)", job_id, e.status)

    def _make(self, job: dict, lease: Lease) -> dict:
        lease.to("opening")
        resolve = self.app.open(lease.check)
        lease.to("downloading")
        files = self._download(job, lease)
        lease.to("building")
        built = Builder(resolve, job, files, lease.check, lease.progress).build()
        folder = Path(tempfile.mkdtemp(prefix="render-", dir=config.cache()))
        try:
            lease.to("rendering")
            video = render(built["project"], built["timeline"], folder, built["start"], built["frames"],
                           lease.check, lease.progress, self.pause)
            lease.to("uploading")
            upload = job["upload"]
            self.cloud.upload(upload["url"], upload["contentType"], video,
                              lambda done, size: lease.progress(100 * done / max(1, size)))
        finally:
            shutil.rmtree(folder, ignore_errors=True)
            try:
                resolve.OpenPage("edit")  # rendering leaves the person on the Deliver page
            except Exception:
                pass  # Resolve was closed; keep the error that says so
        return {"duration": built["frames"] / 30, "warnings": built["warnings"], "ops": built["ops"],
                "resolveVersion": str(resolve.GetVersionString())}

    def _download(self, job: dict, lease: Lease) -> dict:
        """Clips are kept between rebuilds. Sound files are made new for every job (their level can change)
        and get new names, because Resolve keeps using the file it imported first."""
        folder = config.media_folder(job["projectId"])
        config.prune(keep=folder.name)
        job_id = config.safe_name(job["id"])
        used = {s["clipId"] for s in job["edl"]["segments"]}
        files = {"clips": {}, "sound": {}, "voiceover": None}
        wanted = []
        for clip in job["clips"]:
            if clip["id"] not in used:
                continue
            name = config.safe_name(clip["id"], "clip id")
            ext = config.safe_name(str(clip.get("ext") or "mp4").lstrip(".").lower(), "file type")
            files["clips"][clip["id"]] = folder / f"{name}.{ext}"
            wanted.append((clip["url"], files["clips"][clip["id"]]))
            if clip.get("audioUrl"):
                files["sound"][clip["id"]] = folder / f"{name}-{job_id}.wav"
                wanted.append((clip["audioUrl"], files["sound"][clip["id"]]))
        if job.get("voiceover"):
            files["voiceover"] = folder / f"voiceover-{job_id}.wav"
            wanted.append((job["voiceover"]["url"], files["voiceover"]))
        for i, (url, path) in enumerate(wanted):
            if not path.exists():
                self.cloud.download(url, path, lambda done, size, i=i: lease.progress(
                    100 * (i + (done / size if size else 0)) / len(wanted)))
            lease.progress(100 * (i + 1) / len(wanted))
        return files
