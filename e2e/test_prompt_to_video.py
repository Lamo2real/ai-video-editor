"""The real cloud code and the real helper, talking over HTTP. Only AWS, the AI's answers and DaVinci Resolve
itself are stand-ins. Run from the repository's root: python -m pytest e2e"""
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("backend/src", "backend/tests", "link", "link/tests")]

import fake_resolve  # noqa: E402
from cutline_link import __main__ as cli  # noqa: E402
from cutline_link import config  # noqa: E402
from cutline_link.cloud import Cloud  # noqa: E402
from cutline_link.resolve_app import ResolveApp  # noqa: E402
from cutline_link.worker import Worker  # noqa: E402
from test_resolve_link import CLIP, World, make_project  # noqa: E402

from cutline import api, ffmpeg, pipeline  # noqa: E402

try:
    FFMPEG = ffmpeg.exe()
except ffmpeg.FfmpegError:
    FFMPEG = None
pytestmark = pytest.mark.skipif(not FFMPEG, reason="ffmpeg not installed")


def movie(path, seconds, size="1080x1920"):
    subprocess.run([FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=30",
                    "-f", "lavfi", "-i", "sine=frequency=220", "-t", str(seconds), "-c:v", "libx264", "-preset",
                    "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)


class Site:
    """Cutline's address: the API, and the storage behind the signed links."""

    def __init__(self, w):
        site = self
        self.refused = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def reply(self, status, data):
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def body(self):
                return self.rfile.read(int(self.headers["Content-Length"]))

            def key(self, method):
                action, _, rest = self.path.removeprefix("/s3/").partition("/")
                if action != method:
                    site.refused.append(self.path)
                return unquote(rest.partition("?")[0])

            def do_GET(self):
                self.reply(200, w.s3.files[self.key("get_object")])

            def do_PUT(self):
                w.s3.files[self.key("put_object")] = self.body()
                self.reply(200, b"")

            def do_POST(self):
                res = api.handler({"requestContext": {"http": {"method": "POST"}}, "rawPath": self.path,
                                   "body": self.body().decode(),
                                   "headers": {k.lower(): v for k, v in self.headers.items()}}, None)
                self.reply(res["statusCode"], res["body"].encode())

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        w.s3.generate_presigned_url = lambda method, Params, ExpiresIn: \
            f"{self.url}/s3/{method}/{quote(Params['Key'])}?sig=x"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()


@pytest.fixture
def w(monkeypatch, tmp_path):
    monkeypatch.setenv("CUTLINE_LINK_HOME", str(tmp_path / "link"))
    monkeypatch.setattr(config, "install_fonts", lambda target=None: None)
    monkeypatch.setitem(pipeline.TASKS, "prepare", lambda e: {**e, "jobs": [], "done": True})
    world = World(monkeypatch)
    world.site = Site(world)

    def status(project, job):  # the stand-in renders a real file, as long as the marked part of the timeline
        if project.rendering:
            s = project.jobs[job]
            world.rendered.append(s["MarkOut"] - s["MarkIn"] + 1)
            movie(Path(s["TargetDir"], "video.mp4"), world.rendered[-1] / 30)
            project.rendering, project.percent = None, 100
        return {"JobStatus": "Complete", "CompletionPercentage": project.percent}
    world.rendered = []
    monkeypatch.setattr(fake_resolve.Project, "GetRenderJobStatus", status)
    yield world
    world.site.http.shutdown()
    world.site.http.server_close()


@pytest.fixture
def helper(w):
    """Pairs with a code from the app, then works until the test ends."""
    code = w.app("POST", "/resolve/pair")[1]["code"]
    assert cli.main(["pair", code, "--server", w.site.url, "--no-run"]) == 0
    link = config.load()
    w.resolve = fake_resolve.Resolve()
    app = ResolveApp(find=lambda: ("app", "lib", "api"), running=lambda: True, start=lambda program: None,
                     connect=lambda install: w.resolve)
    worker = Worker(Cloud(link["server"], link["token"], pause=0.01), app, every=0.05, pause=0.01)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    yield worker
    worker.stop.set()
    thread.join(20)
    assert not thread.is_alive()


def settle(w, pid, seconds=60):
    """What Step Functions and the open app do: run what was started, and look again."""
    end = time.monotonic() + seconds
    while True:
        w.run_pipeline()
        p = w.app("GET", f"/projects/{pid}")[1]
        if p["status"] != "processing":
            return p
        assert time.monotonic() < end, p
        time.sleep(0.05)


PLAN = {"segments": [{"clipId": CLIP, "in": 0, "out": 1.5}, {"clipId": CLIP, "in": 3, "out": 4.5}], "caption": "Hi"}


def test_pair_make_prompt_and_disconnect(w, helper, tmp_path):
    pid = make_project(w, ready=False)
    movie(tmp_path / "clip.mp4", 10, "320x568")
    w.s3.files[next(iter(w.s3.files))] = (tmp_path / "clip.mp4").read_bytes()

    # The first video.
    w.answers = [PLAN, {"ok": True, "reply": ""}]
    assert w.app("POST", f"/projects/{pid}/generate")[0] == 200
    first = settle(w, pid)
    assert (first["status"], first["error"], first["warnings"]) == ("ready", None, [])
    assert first["render"]["duration"] == pytest.approx(3, abs=0.1) and w.rendered == [90]
    assert w.app("GET", "/resolve")[1]["status"] == "connected"

    # A change in plain words, with a step that only DaVinci Resolve can do.
    ids = [s["id"] for s in first["edl"]["segments"]]
    w.answers = [{"reply": "Steadier and shorter.", "segments": [{"id": ids[0]}],
                  "ops": [{"do": "item", "shot": ids[0], "call": "Stabilize", "args": []}]},
                 {"ok": True, "reply": ""}]
    status, p = w.app("POST", f"/projects/{pid}/prompt", {"text": "Make it steadier and shorter"})
    assert status == 200 and p["messages"][-1]["text"] == "Make it steadier and shorter"
    second = settle(w, pid)
    assert (second["status"], second["error"], second["warnings"]) == ("ready", None, [])
    assert [s["id"] for s in second["edl"]["segments"]] == ids[:1] and w.rendered == [90, 45]
    assert w.project(pid)["ops"][0]["call"] == "Stabilize" and not w.answers
    assert second["messages"][-1]["text"] == "Steadier and shorter."
    assert second["render"]["url"] != first["render"]["url"]
    assert not w.site.refused and not [k for k in w.s3.files if k.startswith("uploads/")]

    # Disconnected in the app: the helper's token is worth nothing any more.
    assert w.app("DELETE", "/resolve")[1]["status"] == "not_connected"
    assert w.project(pid)["status"] == "ready"


def test_cancel_reaches_the_computer(w, helper, monkeypatch):
    pid = make_project(w)
    started, start = threading.Event(), fake_resolve.Project.StartRendering
    monkeypatch.setattr(fake_resolve.Project, "StartRendering",
                        lambda *a: (started.set(), start(*a))[1])
    monkeypatch.setattr(fake_resolve.Project, "GetRenderJobStatus",
                        lambda *_: {"JobStatus": "Rendering", "CompletionPercentage": 1})
    assert w.app("POST", f"/projects/{pid}/render")[0] == 200
    w.run_pipeline()
    assert started.wait(20)
    p = w.app("POST", f"/projects/{pid}/cancel")[1]
    assert p["status"] == "ready" and p["error"] is None
    end = time.monotonic() + 20
    while w.resolve.manager.current.IsRenderingInProgress():
        assert time.monotonic() < end
        time.sleep(0.02)
