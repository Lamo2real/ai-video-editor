import json
import logging
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from fake_resolve import Resolve
from helpers import CloudServer, job, segment

from cutline_link import __main__ as cli
from cutline_link import config, resolve_app
from cutline_link.cloud import Cloud, check_url
from cutline_link.errors import CloudError, LinkError, Offline, Unauthorized
from cutline_link.resolve_app import ResolveApp
from cutline_link.worker import Lease, Worker

LINK = Path(__file__).resolve().parents[1]


@pytest.fixture
def cloud(tmp_path):
    server = CloudServer(tmp_path)
    yield server
    server.close()


def app(resolve, running=True):
    state = {"running": running}
    return ResolveApp(find=lambda: ("app", "lib", "api"), running=lambda: state["running"],
                      start=lambda program: state.update(running=True), connect=lambda install: resolve)


def work(cloud, resolve, until=None, token="secret-token", **kwargs):
    """Run the worker until the job is finished (or `until` says so)."""
    worker = Worker(Cloud(cloud.url, token, pause=0.01), app(resolve, **kwargs), every=0.05, pause=0.01)
    thread = threading.Thread(target=worker.run, daemon=True)
    thread.start()
    end = time.monotonic() + 20
    while not (until() if until else cloud.finished.is_set()):
        assert time.monotonic() < end, cloud.calls[-5:]
        time.sleep(0.01)
    worker.stop.set()
    thread.join(10)
    assert not thread.is_alive()


def test_pair_then_edit_render_upload(cloud, home, capsys, caplog):
    caplog.set_level(logging.INFO, "cutline")
    assert cli.main(["pair", "abcd-2345", "--server", cloud.url + "/ignored", "--no-run"]) == 0
    link = config.load()
    assert link == {"server": cloud.url, "token": "secret-token"}
    if os.name == "posix":
        assert stat.S_IMODE((home / "link.json").stat().st_mode) == 0o600

    data = job([segment(1), segment(2, sfx="pop")], ops=[{"do": "item", "shot": "all", "call": "Stabilize", "args": []},
                                                         {"do": "item", "shot": "all", "call": "Quit", "args": []}])
    data["clips"][0]["audioUrl"] = cloud.url + "/c1.wav"
    data["voiceover"] = {"url": cloud.url + "/vo.wav"}
    cloud.add(data)
    cloud.cut.add("/c1.mov?sig=hidden")  # the first download breaks off
    resolve = Resolve()
    work(cloud, resolve, running=False)  # and Resolve is closed

    (done,) = cloud.named("/done")
    assert done["duration"] == pytest.approx(3.4) and done["resolveVersion"] == "21.0.4.5" and done["warnings"] == []
    assert [o["ok"] for o in done["ops"]] == [True, False]
    assert cloud.uploads == [("/out.mp4?sig=hidden", "video/mp4", b"v" * 5000)]
    steps = [p["step"] for p in cloud.named("/progress")]
    assert list(dict.fromkeys(steps))[0] == "opening"
    project = resolve.manager.current
    assert project.jobs == {} and resolve.page == "edit"
    assert (project.render["MarkIn"], project.render["MarkOut"]) == (108000, 108101)
    assert (config.media_folder("p1") / "c1.mov").read_bytes() == b"clip" * 1000
    assert not list(config.cache().glob("render-*")) and not list(config.cache().rglob("*.part"))
    assert "secret" not in caplog.text and "hidden" not in caplog.text


@pytest.mark.parametrize("step", ["building", "rendering"])
def test_cancel(cloud, step):
    resolve = Resolve()
    resolve.slow = True  # the render never ends by itself
    cloud.cancel_at = step
    if step == "building":  # the fake builds in no time, so hold it until the cloud has said "cancelled"
        def slow_folder():
            end = time.monotonic() + 10
            while step not in [p["step"] for p in cloud.named("/progress")] and time.monotonic() < end:
                time.sleep(0.01)
            return True
        resolve.manager.GotoRootFolder = slow_folder
    cloud.add(job([segment(i) for i in range(30)]))
    work(cloud, resolve, until=lambda: step in [p["step"] for p in cloud.named("/progress")]
         and cloud.calls[-1][0] == "next")
    assert not cloud.uploads and not cloud.named("/done") and not cloud.named("/failed")
    project = resolve.manager.current
    assert not project.IsRenderingInProgress() and project.jobs == {}
    assert bool(project.render) == (step == "rendering")


def test_network_loss_does_not_stop_the_worker(cloud):
    cloud.add(job([segment(1)]))
    cloud.broken = 2
    work(cloud, Resolve())
    assert cloud.named("/done")


def test_resolve_problems_become_sentences(cloud):
    cloud.add(job([segment(1)]))
    work(cloud, Resolve(product="DaVinci Resolve"))
    assert "free version" in cloud.named("/failed")[0]["error"]


def test_resolve_dies_halfway(cloud):
    resolve = Resolve()
    resolve.manager.CreateProject = lambda name: (_ for _ in ()).throw(RuntimeError(cloud.url + "?sig=hidden"))
    cloud.add(job([segment(1)]))
    work(cloud, resolve)
    error = cloud.named("/failed")[0]["error"]
    assert "Restart Resolve" in error and "hidden" not in error


@pytest.mark.parametrize("change", [{"id": "../../x"}, {"ext": "mov/../../x"}])
def test_names_from_the_cloud_cannot_leave_the_folder(cloud, change):
    data = job([segment(1, clipId=change.get("id", "c1"))])
    data["clips"][0].update(change)
    cloud.add(data)
    work(cloud, Resolve())
    assert "can't use" in cloud.named("/failed")[0]["error"]


def test_removed_token_is_forgotten(cloud, monkeypatch):
    config.save(cloud.url, "old-token")
    assert cli.run(app(Resolve())) == cli.NOT_PAIRED
    assert config.load() is None
    assert cli.run(app(Resolve())) == cli.NOT_PAIRED
    # A helper that was just replaced must not remove the new pairing.
    config.save(cloud.url, "new")
    config.forget("old-token")
    assert config.load()["token"] == "new"


def test_401_during_a_job(cloud):
    lease = Lease(Cloud(cloud.url, "wrong"), "j", every=0.01)
    with pytest.raises(Unauthorized), lease:
        while True:
            lease.check()
            time.sleep(0.01)


def test_leftover_render_of_a_killed_helper_is_stopped(cloud):
    resolve = Resolve()
    cloud.add(job([segment(1)]))
    work(cloud, resolve)
    cloud.finished.clear()
    resolve.manager.current.rendering = "old"
    cloud.add(job([segment(1)]))
    work(cloud, resolve)
    assert len(cloud.named("/done")) == 2


def test_cloud_addresses_and_errors(cloud, tmp_path):
    for bad in ("http://example.com", "ftp://x", "file:///etc/passwd", "https://user@evil.com", "", None):
        with pytest.raises(CloudError):
            check_url(bad)
    assert check_url("https://a.b/c") and check_url("http://localhost:1/")
    with pytest.raises(CloudError):  # the real site has no business with this computer's own addresses
        Cloud("https://example.com").download("http://127.0.0.1:8080/x", tmp_path / "x")
    with pytest.raises(Offline):
        Cloud("http://127.0.0.1:9").post("next", {})
    cloud.files["/half"] = b"x" * 10
    client = Cloud(cloud.url, pause=0.01)
    cloud.cut.add("/half")
    with pytest.raises(Offline):
        client.download(cloud.url + "/half", tmp_path / "f", tries=1)
    assert not (tmp_path / "f").exists()


def test_resolve_states():
    assert ResolveApp(find=lambda: None).state()["problem"] == resolve_app.NOT_INSTALLED
    closed = app(None, running=False).state()
    assert closed["installed"] and not closed["running"] and closed["problem"]
    silent = app(None)
    assert silent.state()["studio"] is None and "External scripting" in silent.state()["problem"]
    with pytest.raises(LinkError, match="External scripting"):
        silent.open(lambda: None, seconds=0.05, pause=0.01)
    ready = app(Resolve()).state()
    assert ready == {"installed": True, "running": True, "ready": True, "studio": True, "version": "21.0.4.5",
                     "problem": None}


def test_prune():
    for name, age, size in (("old", 90, 10), ("big", 2, 500), ("new", 0, 500)):
        folder = config.media_folder(name)
        (folder / "a.mov").write_bytes(b"x" * size)
        os.utime(folder, (time.time() - age * 86400,) * 2)
    config.prune(limit=600)
    assert [p.name for p in (config.cache() / "media").iterdir()] == ["new"]


# --- as the desktop app uses it: a separate process ----------------------------------------------

@pytest.fixture(scope="module")
def pyz(tmp_path_factory):
    folder = tmp_path_factory.mktemp("pyz")
    for name in ("a.pyz", "b.pyz"):
        subprocess.run([sys.executable, str(LINK / "build.py"), name], cwd=folder, check=True)
    assert (folder / "a.pyz").read_bytes() == (folder / "b.pyz").read_bytes()
    return str(folder / "a.pyz")


def command(pyz, *args):
    return subprocess.run([sys.executable, pyz, *args], capture_output=True, text=True, timeout=60)


def test_command_line(pyz, cloud, home):
    assert command(pyz, "--help").returncode == 0
    for args in (["pair", "nope", "--no-run"], ["pair", "WRNG2222", "--no-run", "--server", cloud.url],
                 ["pair", "ABCD-2345", "--no-run", "--server", "http://example.com"],
                 ["pair", "ABCD-2345", "--no-run", "--server", "http://127.0.0.1:9"]):
        done = command(pyz, *args)
        assert done.returncode == 1 and done.stderr.strip().endswith(".") and "Traceback" not in done.stderr
    assert command(pyz, "run").returncode == 3
    assert command(pyz, "pair", "ABCD-2345", "--no-run", "--server", cloud.url).returncode == 0
    assert json.loads(command(pyz, "status").stdout)["paired"] is True


def test_one_helper_and_a_kill_releases_it(pyz, cloud, home):
    config.save(cloud.url, "secret-token")
    first = subprocess.Popen([sys.executable, pyz, "run"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 20
        while not cloud.named("next") and time.monotonic() < end:
            time.sleep(0.05)
        assert command(pyz, "run").returncode == 4
        assert json.loads(command(pyz, "status").stdout)["running"] is True
    finally:
        first.kill()
        first.wait()
    assert json.loads(command(pyz, "status").stdout)["running"] is False
    log = (home / "link.log").read_text()
    assert "started" in log and "secret" not in log
    cloud.token = "changed"
    assert command(pyz, "run").returncode == 3
    assert json.loads(command(pyz, "status").stdout)["paired"] is False


def test_bundled_sounds_and_fonts(tmp_path):
    from cutline_link.builder import _wav_frames
    assert [_wav_frames(config.asset(f"{n}.wav")) for n in ("whoosh", "pop", "riser")] == [18, 6, 33]
    assert config.asset("fonts/Montserrat-Bold.ttf").stat().st_size > 100000


def test_a_running_helper_takes_over_a_new_connection(cloud, home):
    config.save(cloud.url, "old-token")
    answer, tokens = cloud.answer, []

    def pairs_meanwhile(path, body, auth):
        tokens.append(auth)
        if auth == "Bearer old-token":  # `pair` was run in another window
            config.save(cloud.url, "secret-token")
        elif tokens.count(auth) == 2:
            cloud.token = "gone"  # disconnected for real: now it stops
        return answer(path, body, auth)
    cloud.answer = pairs_meanwhile
    assert cli.run(app(Resolve()), pause=0.01) == cli.NOT_PAIRED
    assert tokens == ["Bearer old-token", "Bearer secret-token", "Bearer secret-token"] and config.load() is None
