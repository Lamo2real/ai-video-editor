"""Pairing, the job queue and the pipeline around DaVinci Resolve, from the API down to the fake AWS."""
import json
import os
import threading

import pytest

from cutline import api, editor, ffmpeg, pipeline, resolve_link, store, users
from cutline import common as c
from cutline.edl import empty, normalize
from fakes import S3, Dynamo, Sfn

UID, OWNER = "u1", "owner@example.com"
READY = {"installed": True, "running": True, "ready": True, "studio": True, "version": "21.0.4", "problem": None}


class World:
    def __init__(self, monkeypatch):
        self.db, self.s3, self.sfn, self.now = Dynamo(), S3(), Sfn(), 1_800_000_000.0
        self.answers, self.asked = [], []
        for name in ("table", "s3", "sfn"):
            fake = {"table": self.db, "s3": self.s3, "sfn": self.sfn}[name]
            monkeypatch.setattr(c, name, lambda fake=fake: fake)
        monkeypatch.setattr(resolve_link.time, "time", lambda: self.now)
        monkeypatch.setenv("OWNER_EMAIL", OWNER)
        monkeypatch.setattr(editor.ai, "complete", self.complete)
        monkeypatch.setattr(users, "sub_for", lambda email: UID)

    def complete(self, model, system, parts, **_):
        self.asked.append((model, system, parts))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return (answer if isinstance(answer, str) else json.dumps(answer)), model

    # the app
    def app(self, method, path, body=None, act_as=None, sub=UID, email="me@example.com"):
        claims = {"sub": sub, "email": email, "email_verified": "true"}
        event = {"requestContext": {"http": {"method": method}, "authorizer": {"jwt": {"claims": claims}}},
                 "rawPath": "/api" + path, "body": json.dumps(body) if body is not None else None,
                 "headers": {"x-cutline-as": act_as} if act_as else {}}
        res = api.handler(event, None)
        return res["statusCode"], json.loads(res["body"])

    # the helper: no Cognito claims at all
    def link(self, path, body=None, token=None):
        event = {"requestContext": {"http": {"method": "POST"}}, "rawPath": "/api/link/" + path,
                 "body": json.dumps(body or {}), "headers": {"authorization": f"Bearer {token}"} if token else {}}
        res = api.handler(event, None)
        return res["statusCode"], json.loads(res["body"])

    def pair(self, sub=UID):
        code = self.app("POST", "/resolve/pair", sub=sub)[1]["code"]
        status, body = self.link("pair", {"code": code, "machine": "Studio Mac", "os": "mac", "version": "1.0"})
        assert status == 200
        return body["token"]

    def next(self, token, **state):
        status, body = self.link("next", {"version": "1.0", "resolve": {**READY, **state}}, token)
        assert status == 200
        return body

    # Step Functions, following the state machine in infra/main/compute.tf
    def run_pipeline(self):
        while self.sfn.started:
            event, task = self.sfn.started.pop(0), None
            task = {"generate": "prepare", "prompt": "revise", "finish": "finish"}.get(event["mode"], "dispatch")
            while task:
                try:
                    event = pipeline.handler({**event, "task": task}, None)
                except Exception as e:  # noqa: BLE001 - what Catch does
                    cause = json.dumps({"errorMessage": str(e), "errorType": type(e).__name__})
                    pipeline.handler({**event, "task": "fail", "error": {"Error": type(e).__name__, "Cause": cause}}, None)
                    break
                task = {"prepare": "plan", "plan": "dispatch", "revise": "dispatch" if event.get("changed") else None,
                        "finish": "dispatch" if event.get("again") else None}.get(task)

    def project(self, pid):
        return store.get(UID, pid)

    def jobs(self):
        return [c.from_ddb(v) for (p, s), v in self.db.items.items() if s.startswith("JOB#")]


@pytest.fixture
def w(monkeypatch):
    return World(monkeypatch)


CLIP = "c" * 12


def edl_for(*spans):
    return normalize({**empty(), "segments": [{"id": f"s{i}", "clipId": CLIP, "in": a, "out": b}
                                              for i, (a, b) in enumerate(spans)]}, {CLIP: 10.0})


@pytest.fixture
def media(monkeypatch):
    """Fake ffmpeg work, so these tests are about the queue."""
    monkeypatch.setattr(ffmpeg, "check_video", lambda path: {"duration": 3.0, "width": 1080, "height": 1920, "hasAudio": True})

    def write(*args):
        with open(next(a for a in args[1:] if isinstance(a, str)), "wb") as f:
            f.write(b"made")
    monkeypatch.setattr(ffmpeg, "master", write)
    monkeypatch.setattr(ffmpeg, "voice_wav", write)
    monkeypatch.setattr(ffmpeg, "clip_wav", write)
    monkeypatch.setattr(ffmpeg, "poster", lambda path, duration, out: write(path, out))
    monkeypatch.setattr(ffmpeg, "contact_sheet", lambda path, d, tiles, out, *_: (write(path, out), d / tiles)[1])


def make_project(w, ready=True, **fields):
    p = store.create(UID, "Kitchen")
    clip = {"id": CLIP, "filename": "a.mov", "order": 0, "status": "uploaded", "duration": 10.0, "hasAudio": True,
            "width": 1080, "height": 1920, "key": f"users/{UID}/projects/{p['id']}/clips/{CLIP}.mov"}
    w.s3.files[clip["key"]] = b"clip"
    done = {"status": "ready", "edl": edl_for((0, 1.5), (2, 3.5)),
            "render": {"key": "old.mp4", "posterKey": "old.jpg", "duration": 3.0, "renderedAt": "x"}} if ready else {}
    store.update(UID, p["id"], clips=[clip], **done, **fields)
    return p["id"]


def finish_job(w, token, job, **report):
    key = next(j for j in w.jobs() if j["id"] == job["id"])["uploadKey"]
    w.s3.files[key] = b"video"
    assert w.link(f"jobs/{job['id']}/done", {"duration": 3.0, "warnings": [], "ops": [], "resolveVersion": "21.0.4",
                                             **report}, token) == (200, {"ok": True})
    w.run_pipeline()


# ---- pairing -------------------------------------------------------------------------------------

def test_pairing_gives_a_token_and_a_status(w):
    assert w.app("GET", "/resolve")[1]["status"] == "not_connected"
    token = w.pair()
    assert w.app("GET", "/resolve")[1]["status"] == "needs_attention"
    w.next(token)
    status = w.app("GET", "/resolve")[1]
    assert status["status"] == "connected" and status["machine"] == "Studio Mac" and status["resolveVersion"] == "21.0.4"
    w.next(token, ready=False, problem="Open DaVinci Resolve.")
    status = w.app("GET", "/resolve")[1]
    assert (status["status"], status["problem"]) == ("needs_attention", "Open DaVinci Resolve.")
    w.now += 46
    assert w.app("GET", "/resolve")[1]["status"] == "offline"


def test_only_hashes_are_stored(w):
    code = w.app("POST", "/resolve/pair")[1]["code"]
    assert code.replace("-", "") not in repr(w.db.items) and code not in repr(w.db.items)
    token = w.link("pair", {"code": code.lower(), "machine": "m", "os": "linux"})[1]["token"]
    assert token not in repr(w.db.items) and len(token) >= 43


def test_wrong_expired_and_used_codes_are_refused(w):
    body = {"machine": "m", "os": "mac", "version": "1"}
    assert w.link("pair", {**body, "code": "AAAA-AAAA"})[0] == 400
    assert w.link("pair", {**body, "code": ""})[0] == 400
    code = w.app("POST", "/resolve/pair")[1]["code"]
    assert w.link("pair", {**body, "code": code, "os": "beos"})[0] == 400  # does not use up the code
    w.now += 601  # DynamoDB has not removed it yet
    assert w.link("pair", {**body, "code": code})[0] == 400
    first, second = (w.app("POST", "/resolve/pair")[1]["code"] for _ in range(2))
    assert w.link("pair", {**body, "code": first})[0] == 400  # replaced by the newer one
    assert w.link("pair", {**body, "code": second})[0] == 200
    assert w.link("pair", {**body, "code": second})[0] == 400


def test_two_computers_cannot_use_one_code(w):
    code, results = w.app("POST", "/resolve/pair")[1]["code"], []
    threads = [threading.Thread(target=lambda: results.append(
        w.link("pair", {"code": code, "machine": "m", "os": "mac"})[0])) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [200] + [400] * 7


def test_token_stops_working_when_removed_or_replaced(w):
    assert w.link("next")[0] == 401 and w.link("next", token="x" * 43)[0] == 401
    old = w.pair()
    new = w.pair()
    assert w.link("next", {}, old)[0] == 401 and w.link("next", {}, new)[0] == 200
    assert w.app("DELETE", "/resolve")[1]["status"] == "not_connected"
    for path in ("next", "jobs/abcdef123456/progress", "jobs/abcdef123456/done", "jobs/abcdef123456/failed"):
        assert w.link(path, {}, new)[0] == 401
    assert not [k for k in w.db.items if k[0].startswith(("LINK#", "PAIR#")) or k[1] == "RESOLVE"]


def test_link_routes_are_post_only_and_known(w):
    token = w.pair()
    assert w.link("nope", {}, token)[0] == 404
    assert w.app("GET", "/link/next")[0] == 404


def test_removing_a_person_removes_their_computer_and_jobs(w, media):
    token = w.pair()
    pid = make_project(w)
    w.app("POST", f"/projects/{pid}/render")
    w.run_pipeline()
    w.app("POST", "/resolve/pair")  # an unused code
    users._delete_data(UID)
    assert w.db.items == {} and w.link("next", {}, token)[0] == 401


def test_an_account_that_is_turned_off_loses_its_computer_and_cannot_pair(w):
    token, code = w.pair(), w.app("POST", "/resolve/pair")[1]["code"]
    resolve_link.block(UID)
    assert w.link("next", {}, token)[0] == 401
    assert w.link("pair", {"code": code, "os": "mac"})[0] == 400
    assert w.app("POST", "/resolve/pair")[0] == 403  # their sign-in still works for a while
    resolve_link.unblock(UID)
    assert w.link("next", {}, w.pair())[0] == 200


def test_disconnecting_also_ends_the_code(w):
    code = w.app("POST", "/resolve/pair")[1]["code"]
    w.app("DELETE", "/resolve")
    assert w.link("pair", {"code": code, "os": "mac"})[0] == 400


def test_owner_may_prompt_and_look_for_others_but_not_pair(w, media):
    def as_owner(method, path, body=None):
        return w.app(method, path, body, act_as="friend@example.com", sub="owner-sub", email=OWNER)
    w.next(w.pair())
    pid = make_project(w)
    assert as_owner("GET", "/resolve")[1]["status"] == "connected"
    assert as_owner("POST", "/resolve/pair")[0] == 403 and as_owner("DELETE", "/resolve")[0] == 403
    assert as_owner("POST", f"/projects/{pid}/prompt", {"text": "Shorter"})[0] == 200
    assert as_owner("POST", f"/projects/{pid}/cancel")[1]["status"] == "ready"


# ---- needs a computer ----------------------------------------------------------------------------

def test_work_needs_a_connected_computer(w):
    pid = make_project(w, pendingVoiceover={"key": "v"})
    for path, body in (("generate", None), ("render", None), ("prompt", {"text": "x"}), ("voiceover/complete", None)):
        assert w.app("POST", f"/projects/{pid}/{path}", body) == (409, {"error": "Connect DaVinci Resolve first."})
    assert not w.sfn.started and w.project(pid)["status"] == "ready"


def test_removing_a_voiceover_without_a_computer_only_removes_it(w):
    pid = make_project(w, voiceover={"key": "v"})
    p = w.app("DELETE", f"/projects/{pid}/voiceover")[1]
    assert p["voiceover"] is None and p["status"] == "ready" and not w.sfn.started
    w.pair()
    store.update(UID, pid, voiceover={"key": "v"})
    assert w.app("DELETE", f"/projects/{pid}/voiceover")[1]["status"] == "processing" and w.sfn.started


def test_prompt_is_checked(w):
    w.pair()
    pid = make_project(w)
    assert w.app("POST", f"/projects/{pid}/prompt", {"text": "  "})[0] == 400
    assert w.app("POST", f"/projects/{pid}/prompt", {"text": "x" * 2001})[0] == 400
    assert w.app("POST", f"/projects/{make_project(w, ready=False)}/prompt", {"text": "x"})[0] == 400


def test_a_pipeline_that_cannot_start_leaves_the_video_usable(w):
    w.pair()
    pid, w.sfn.broken = make_project(w), True
    assert w.app("POST", f"/projects/{pid}/render")[0] == 500
    assert w.project(pid)["status"] == "ready" and w.project(pid)["error"]


# ---- the queue -----------------------------------------------------------------------------------

def queue_render(w, pid=None):
    pid = pid or make_project(w)
    assert w.app("POST", f"/projects/{pid}/render")[0] == 200
    w.run_pipeline()
    assert w.project(pid)["stage"] == "waiting"
    return pid


def test_a_job_is_complete_and_signed_when_handed_out(w, media):
    token = w.pair()
    pid = queue_render(w)
    assert "https://" not in repr(w.jobs())
    job = w.next(token)["job"]
    assert job["projectId"] == pid and job["title"] == "Kitchen" and job["voiceover"] is None
    assert job["clips"] == [{"id": CLIP, "filename": "a.mov", "ext": "mov", "width": 1080, "height": 1920,
                             "duration": 10, "hasAudio": True, "audioUrl": None,
                             "url": job["clips"][0]["url"]}]
    assert "/get_object/" in job["clips"][0]["url"] and "/put_object/" in job["upload"]["url"]
    assert job["upload"]["contentType"] == "video/mp4" and job["ops"] == []
    assert w.project(pid)["stage"] == "building"


def test_polling_is_quick_only_while_there_is_work(w, media):
    token = w.pair()
    w.now += 4000
    assert w.next(token) == {"job": None, "pollSeconds": 10}
    pid = make_project(w)
    w.app("POST", f"/projects/{pid}/render")
    assert w.next(token) == {"job": None, "pollSeconds": 3}


def test_oldest_job_first_and_never_twice(w, media):
    token = w.pair()
    first = queue_render(w)
    w.now += 1
    second = queue_render(w)
    got, barrier = [], threading.Barrier(6)

    def ask():
        barrier.wait()
        got.append(w.next(token)["job"])
    threads = [threading.Thread(target=ask) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(j["projectId"] for j in got if j) == sorted([first, second])


def test_job_waits_while_resolve_needs_the_person_but_not_while_it_is_closed(w, media):
    token = w.pair()
    queue_render(w)
    assert w.next(token, ready=False, problem="A message is open")["job"] is None
    assert w.next(token, ready=False, running=False)["job"]  # the helper opens Resolve itself


def test_progress_renews_the_lease_and_shows_the_stage(w, media):
    token = w.pair()
    pid = queue_render(w)
    job = w.next(token)["job"]
    seen = []
    for step, percent in (("opening", 0), ("downloading", 100), ("building", 100), ("rendering", 40), ("uploading", 250)):
        w.now += 170
        assert w.link(f"jobs/{job['id']}/progress", {"step": step, "percent": percent}, token) == (200, {"cancelled": False})
        p = w.app("GET", f"/projects/{pid}")[1]
        seen.append((p["stage"], p["progress"]))
    assert seen == [("building", 0), ("building", 50), ("building", 100), ("rendering", 40), ("uploading", 100)]
    assert w.link(f"jobs/{job['id']}/progress", {"step": "hacking"}, token)[0] == 400
    assert w.next(token)["job"] is None


def test_a_lost_lease_goes_back_in_the_queue_and_the_third_loss_fails(w, media):
    token = w.pair()
    pid = queue_render(w)
    for _ in range(2):
        assert w.next(token)["job"]
        w.now += 181
        assert w.app("GET", f"/projects/{pid}")[1]["stage"] == "waiting"  # noticed without the helper
    assert w.next(token)["job"]
    w.now += 181
    assert w.next(token)["job"] is None
    p = w.project(pid)
    assert p["status"] == "ready" and "three times" in p["error"] and p["render"]["key"] == "old.mp4"
    assert w.app("POST", f"/projects/{pid}/render")[0] == 200


def test_a_computer_that_slept_takes_its_job_up_again(w, media):
    token = w.pair()
    pid = queue_render(w)
    job = w.next(token)["job"]
    w.now += 181
    w.app("GET", f"/projects/{pid}")
    assert w.link(f"jobs/{job['id']}/progress", {"step": "rendering", "percent": 5}, token)[1] == {"cancelled": False}
    assert w.next(token)["job"] is None and w.project(pid)["stage"] == "rendering"


def test_a_new_computer_gets_the_job_of_the_old_one_at_once(w, media):
    pid_token = w.pair()
    queue_render(w)
    job = w.next(pid_token)["job"]
    assert w.next(w.pair())["job"]["id"] == job["id"]
    assert w.link(f"jobs/{job['id']}/done", {}, pid_token)[0] == 401


def test_waiting_for_an_offline_computer_is_never_stale(w, media, monkeypatch):
    w.pair()
    pid = queue_render(w)
    old = {"updatedAt": "2020-01-01T00:00:00Z"}
    w.db.items[(f"USER#{UID}", f"PROJECT#{pid}")].update(old)
    assert w.app("POST", f"/projects/{pid}/render")[0] == 409
    resolve_link.delete_jobs(UID, pid)  # nothing is waiting any more, so an old project may start again
    assert w.app("POST", f"/projects/{pid}/render")[0] == 200


def test_cancel_during_a_job(w, media):
    token = w.pair()
    pid = queue_render(w)
    job = w.next(token)["job"]
    p = w.app("POST", f"/projects/{pid}/cancel")[1]
    assert p["status"] == "ready" and p["stage"] is None and p["error"] is None
    assert w.link(f"jobs/{job['id']}/progress", {"step": "rendering", "percent": 5}, token)[1] == {"cancelled": True}
    assert w.link(f"jobs/{job['id']}/done", {"duration": 3}, token) == (200, {"ok": True})
    assert w.link(f"jobs/{job['id']}/failed", {"error": "x"}, token) == (200, {"ok": True})
    assert not w.sfn.started and w.project(pid)["error"] is None and w.project(pid)["render"]["key"] == "old.mp4"
    assert w.app("POST", f"/projects/{pid}/cancel")[0] == 200  # nothing left to cancel


def test_cancel_without_a_video_goes_back_to_draft_and_stops_the_pipeline(w, media):
    w.pair()
    pid = make_project(w, ready=False)
    w.app("POST", f"/projects/{pid}/generate")
    assert w.app("POST", f"/projects/{pid}/cancel")[1]["status"] == "draft"
    w.run_pipeline()  # it was already on its way
    p = w.project(pid)
    assert p["status"] == "draft" and p["edl"] is None and p["error"] is None and not w.jobs()


def test_a_job_of_older_work_is_replaced(w, media):
    token = w.pair()
    pid = queue_render(w)
    job = w.next(token)["job"]
    w.app("POST", f"/projects/{pid}/cancel")
    queue_render(w, pid)
    assert w.link(f"jobs/{job['id']}/done", {}, token)[1] == {"ok": True}
    assert not w.sfn.started and w.project(pid)["stage"] == "waiting"
    assert w.next(token)["job"]["id"] != job["id"]


def test_reports_about_someone_elses_job_change_nothing(w, media):
    token, stranger = w.pair(), w.pair(sub="u2")
    pid = queue_render(w)
    job = w.next(token)["job"]
    assert w.next(stranger)["job"] is None
    assert w.link(f"jobs/{job['id']}/progress", {"step": "rendering"}, stranger)[1] == {"cancelled": True}
    for end in ("done", "failed"):
        assert w.link(f"jobs/{job['id']}/{end}", {}, stranger) == (200, {"ok": True})
    assert not w.sfn.started and w.project(pid)["stage"] == "building"
    assert next(j for j in w.jobs())["status"] == "leased"


def test_a_repeated_done_starts_one_check_even_after_an_outage(w, media):
    token = w.pair()
    queue_render(w)
    job = w.next(token)["job"]
    w.sfn.broken = True
    assert w.link(f"jobs/{job['id']}/done", {}, token)[0] == 500
    w.sfn.broken = False
    for _ in range(3):
        assert w.link(f"jobs/{job['id']}/done", {}, token)[0] == 200
    assert len(w.sfn.started) == 1 and w.sfn.started[0]["mode"] == "finish"


def test_work_from_before_run_ids_can_be_cancelled(w, media):
    pid = make_project(w)
    store.update(UID, pid, status="processing", stage="rendering")
    status, p = w.app("POST", f"/projects/{pid}/cancel")
    assert status == 200 and p["status"] == "ready"


def test_a_failed_job_keeps_the_good_video_and_hand_edits(w, media):
    token = w.pair()
    mine = edl_for((0, 1), (4, 5))
    pid = make_project(w)
    w.app("PUT", f"/projects/{pid}/edl", {"edl": mine})
    queue_render(w, pid)
    job = w.next(token)["job"]
    w.link(f"jobs/{job['id']}/failed", {"error": "The disk is\nfull."}, token)
    p = w.app("GET", f"/projects/{pid}")[1]
    assert p["status"] == "ready" and p["error"] == "The disk is full." and p["render"]
    assert p["edl"]["segments"] == mine["segments"]  # the person's own work stays


def test_deleting_a_project_deletes_its_jobs(w, media):
    w.pair()
    pid = queue_render(w)
    w.app("POST", f"/projects/{pid}/cancel")
    assert w.app("DELETE", f"/projects/{pid}")[0] == 200
    assert not w.jobs() and not [k for k in w.db.items if pid in k[1]]


def test_a_video_waiting_for_the_computer_can_be_deleted(w, media):
    token = w.pair()
    pid = queue_render(w)
    assert w.app("DELETE", f"/projects/{pid}") == (200, {"ok": True})
    assert not w.jobs() and not [k for k in w.db.items if pid in k[1]]
    assert w.next(token)["job"] is None
    assert w.app("GET", f"/projects/{pid}")[0] == 404
    assert w.app("DELETE", f"/projects/{pid}")[0] == 404


def test_a_video_is_not_deleted_while_it_is_being_posted(w):
    pid = make_project(w)
    store.update(UID, pid, publications=[{"platform": "youtube", "status": "publishing"}])
    status, body = w.app("DELETE", f"/projects/{pid}")
    assert status == 409 and "being posted" in body["error"] and w.project(pid)
    store.update(UID, pid, publications=[{"platform": "youtube", "status": "published"}])
    assert w.app("DELETE", f"/projects/{pid}")[0] == 200 and not w.project(pid)


# ---- from clips to a finished video --------------------------------------------------------------

def generate(w, monkeypatch, pid):
    monkeypatch.setattr(pipeline, "prepare", lambda e: {**e, "jobs": [], "done": True})
    monkeypatch.setitem(pipeline.TASKS, "prepare", pipeline.prepare)
    assert w.app("POST", f"/projects/{pid}/generate")[0] == 200
    w.run_pipeline()


PLAN = {"segments": [{"clipId": CLIP, "in": 0, "out": 1.5}, {"clipId": CLIP, "in": 3, "out": 4.5}], "caption": "Hi #x"}


def test_generate_to_ready(w, media, monkeypatch):
    token = w.pair()
    pid = make_project(w, ready=False)
    w.answers = [PLAN, {"ok": True, "reply": ""}]
    generate(w, monkeypatch, pid)
    p = w.project(pid)
    assert p["stage"] == "waiting" and p["planModel"] == "Claude Opus 5.6" and p["suggestedCaption"] == "Hi #x"
    job = w.next(token)["job"]
    assert len(job["edl"]["segments"]) == 2
    finish_job(w, token, job, warnings=["A timelapse plays at normal speed."])
    p = w.app("GET", f"/projects/{pid}")[1]
    assert p["status"] == "ready" and p["stage"] is None and p["error"] is None and p["render"]["duration"] == 3
    assert p["warnings"] == ["A timelapse plays at normal speed."] and p["messages"] == []
    assert not [k for k in w.s3.files if k.startswith("uploads/")]
    review = w.asked[-1]
    assert any(part[0] == "jpeg" for part in review[2]) and "A timelapse plays" in repr(review[2])
    assert not w.sfn.started


def test_first_video_that_fails_to_build_can_be_tried_again(w, media, monkeypatch):
    token = w.pair()
    pid = make_project(w, ready=False)
    w.answers = [PLAN]
    generate(w, monkeypatch, pid)
    w.link(f"jobs/{w.next(token)['job']['id']}/failed", {"error": "Resolve crashed."}, token)
    p = w.project(pid)
    assert p["status"] == "failed" and p["error"] == "Resolve crashed." and len(p["edl"]["segments"]) == 2
    assert w.app("POST", f"/projects/{pid}/render")[0] == 200


def test_the_ai_corrects_its_edit_once(w, media, monkeypatch):
    token = w.pair()
    pid = make_project(w)
    keep = [{"id": "s0"}, {"id": "s1"}]
    grade = {"do": "item", "shot": "all", "call": "SetCDL", "args": [{"Saturation": "0"}]}
    stabilize = {"do": "item", "shot": "s1", "call": "Stabilize", "args": []}
    w.answers = [{"reply": "Now black and white and steady.", "segments": keep, "ops": [grade, stabilize]},
                 {"reply": "Shot 2 could not be steadied, so I left it as it was.", "ops": [grade]}]
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Black and white, and steady"})
    w.run_pipeline()
    job = w.next(token)["job"]
    assert job["ops"] == [grade, stabilize]
    finish_job(w, token, job, ops=[{"index": 0, "ok": True, "error": None}, {"index": 1, "ok": False, "error": "It said no."}])
    p = w.project(pid)
    assert p["status"] == "processing" and p["stage"] == "waiting" and p["render"]["key"] != "old.mp4"
    assert p["warnings"] == ["Stabilize on shot 2 did not work: It said no."]
    second = w.next(token)["job"]
    assert second["ops"] == [grade] and second["id"] != job["id"]
    finish_job(w, token, second)  # no AI answer is left: a second look would fail the test
    p = w.app("GET", f"/projects/{pid}")[1]
    assert p["status"] == "ready" and p["ops"] == [grade] and p["warnings"] == [] and not w.answers
    assert [(m["role"], m["model"]) for m in p["messages"]] == [
        ("user", None), ("assistant", "Claude Opus 5.6"), ("assistant", "Claude Opus 5.6")]


def test_when_the_correction_fails_the_first_video_and_its_edit_stay(w, media):
    token = w.pair()
    pid = make_project(w)
    op = {"do": "fusion", "shot": "s0", "tool": "Blur", "inputs": {"XBlurSize": 4}}
    w.answers = [{"reply": "Softer.", "ops": [op]}, {"reply": "Too soft, removed.", "ops": []}]
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Softer"})
    w.run_pipeline()
    finish_job(w, token, w.next(token)["job"])
    render = w.project(pid)["render"]
    w.link(f"jobs/{w.next(token)['job']['id']}/failed", {"error": "Crashed."}, token)
    p = w.project(pid)
    assert p["status"] == "ready" and p["ops"] == [op] and p["render"] == render


@pytest.mark.parametrize("answer", [RuntimeError("no model"), "not json", {"segments": "junk"}])
def test_a_failed_check_accepts_the_video(w, media, monkeypatch, answer):
    token = w.pair()
    pid = make_project(w)
    w.answers = [{"reply": "Shorter now.", "segments": [{"id": "s0"}]}, answer, answer]
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Shorter"})
    w.run_pipeline()
    monkeypatch.setattr(ffmpeg, "check_video", lambda p: {"duration": 1.5, "width": 1080, "height": 1920, "hasAudio": True})
    finish_job(w, token, w.next(token)["job"])
    p = w.project(pid)
    assert p["status"] == "ready" and p["error"] is None and p["render"]["duration"] == 1.5


def test_a_hand_edit_render_is_not_judged_by_the_ai(w, media):
    token = w.pair()
    pid = queue_render(w)
    finish_job(w, token, w.next(token)["job"])
    assert w.project(pid)["status"] == "ready" and not w.asked


def test_a_video_of_the_wrong_length_or_a_broken_one_is_refused(w, media, monkeypatch):
    token = w.pair()
    pid = queue_render(w)
    monkeypatch.setattr(ffmpeg, "check_video", lambda p: {"duration": 9.0, "width": 1, "height": 1, "hasAudio": False})
    finish_job(w, token, w.next(token)["job"])
    p = w.project(pid)
    assert p["status"] == "ready" and "9 s instead of 3 s" in p["error"] and p["render"]["key"] == "old.mp4"

    def broken(_p):
        raise ffmpeg.FfmpegError("moov atom not found")
    monkeypatch.setattr(ffmpeg, "check_video", broken)
    queue_render(w, pid)
    finish_job(w, token, w.next(token)["job"])
    assert "damaged" in w.project(pid)["error"] and w.project(pid)["render"]["key"] == "old.mp4"


def test_a_project_deleted_while_its_video_is_finished_leaves_no_files(w, media, monkeypatch):
    token = w.pair()
    pid = queue_render(w)
    job, make = w.next(token)["job"], ffmpeg.master

    def slow(*args):
        w.app("POST", f"/projects/{pid}/cancel")
        assert w.app("DELETE", f"/projects/{pid}")[0] == 200
        make(*args)
    monkeypatch.setattr(ffmpeg, "master", slow)
    try:
        finish_job(w, token, job)
    except Exception:  # noqa: BLE001 - the project is gone, so its failure can't be noted either
        pass
    assert not w.s3.files


# ---- prompts that fail ---------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["ai", "job", "cancel"])
def test_the_old_edit_comes_back_when_a_prompt_fails(w, media, how):
    token = w.pair()
    old_op = {"do": "item", "shot": "all", "call": "SetCDL", "args": [{"Saturation": "1.2"}]}
    pid = make_project(w, ops=[old_op], planModel="GPT-6.3 Astra")
    before = w.project(pid)
    good = {"reply": "Done.", "segments": [{"id": "s1"}], "ops": []}
    w.answers = ["nonsense", "nonsense"] if how == "ai" else [good]
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Only the second shot"})
    w.run_pipeline()
    if how != "ai":
        assert len(w.project(pid)["edl"]["segments"]) == 1
        job = w.next(token)["job"]
        if how == "job":
            w.link(f"jobs/{job['id']}/failed", {"error": "Resolve crashed."}, token)
        else:
            w.app("POST", f"/projects/{pid}/cancel")
    p = w.project(pid)
    assert p["status"] == "ready" and bool(p["error"]) == (how != "cancel")
    for k in ("edl", "ops", "render", "planModel"):
        assert p[k] == before[k]
    assert p["messages"][0]["text"] == "Only the second shot"


def test_an_answer_without_changes_builds_nothing(w, media):
    w.pair()
    pid = make_project(w)
    w.answers = [{"reply": "I can't add music.", "segments": None, "ops": None}]
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Add music"})
    w.run_pipeline()
    p = w.project(pid)
    assert p["status"] == "ready" and not w.jobs() and p["messages"][-1]["text"] == "I can't add music."


def test_unexpected_errors_are_not_shown_to_the_person(w, media, monkeypatch):
    w.pair()
    pid = make_project(w)
    monkeypatch.setattr(pipeline, "_clip_sound", None)
    monkeypatch.setattr(pipeline, "normalize", lambda *a: {}["secret"])
    w.app("POST", f"/projects/{pid}/render")
    w.run_pipeline()
    assert "secret" not in w.project(pid)["error"] and w.project(pid)["status"] == "ready"


# ---- sound levels --------------------------------------------------------------------------------

def test_voiceover_ducks_the_clips(w, media, monkeypatch):
    token, levels = w.pair(), []
    made = ffmpeg.clip_wav
    monkeypatch.setattr(ffmpeg, "clip_wav", lambda src, out, gain: (levels.append(gain), made(src, out))[1])
    monkeypatch.setattr(ffmpeg, "voice_wav", lambda src, out, gain, s: (levels.append((gain, s)), made(src, out))[1])
    pid = make_project(w, pendingVoiceover={"key": "users/u1/v/abc"})
    w.s3.files["users/u1/v/abc"] = b"voice"
    assert w.app("POST", f"/projects/{pid}/voiceover/complete")[1]["stage"] == "voiceover"
    w.run_pipeline()
    job = w.next(token)["job"]
    assert levels == [(1, 3.0), pytest.approx(0.251, abs=0.001)]
    assert job["voiceover"]["url"].endswith("?expires=21600") and ".wav" in job["clips"][0]["audioUrl"]
    finish_job(w, token, job)
    queue_render(w, pid)
    assert len(levels) == 2 and w.next(token)["job"]["clips"][0]["audioUrl"]  # the same WAV files are used again


def test_timelapses_and_silent_clips_get_no_sound_file(w, media):
    token = w.pair()
    edl = edl_for((0, 8))
    edl["segments"][0].update({"out": 8, "speed": 6})
    edl["audio"]["originalGain"] = 0.5
    pid = make_project(w)
    store.update(UID, pid, edl=edl)
    queue_render(w, pid)
    assert w.next(token)["job"]["clips"][0]["audioUrl"] is None


# ---- old projects --------------------------------------------------------------------------------

def test_projects_from_before_resolve_still_open_and_change(w, media):
    w.pair()
    pid = make_project(w)
    item = w.db.items[(f"USER#{UID}", f"PROJECT#{pid}")]
    for k in ("ops", "messages", "warnings", "progress"):
        item.pop(k)
    p = w.app("GET", f"/projects/{pid}")[1]
    assert (p["ops"], p["messages"], p["warnings"], p["progress"]) == ([], [], [], None)
    w.answers = [{"reply": "Shorter.", "segments": [{"id": "s0"}]}]
    w.s3.files["old.mp4"] = b"old video"  # has no saved timeline image: one is made
    w.app("POST", f"/projects/{pid}/prompt", {"text": "Shorter"})
    w.run_pipeline()
    assert w.project(pid)["stage"] == "waiting" and any(x[0] == "jpeg" for x in w.asked[0][2])


def test_only_the_newest_messages_are_kept():
    p = {"messages": []}
    for i in range(60):
        p["messages"] = store.with_message(p, store.message("user", f"m{i}"))
    assert len(p["messages"]) == 40 and p["messages"][-1]["text"] == "m59"
    for _ in range(40):
        p["messages"] = store.with_message(p, store.message("user", "語" * 2000))
    assert sum(len(m["text"].encode()) for m in p["messages"]) <= store.MESSAGES_BYTES


# ---- real sound and video files ------------------------------------------------------------------

try:
    ffmpeg.exe()
    HAVE_FFMPEG = True
except ffmpeg.FfmpegError:
    HAVE_FFMPEG = False
needs_ffmpeg = pytest.mark.skipif(not HAVE_FFMPEG, reason="ffmpeg not installed")


def _volume(path):
    err = ffmpeg.run(["-i", str(path), "-af", "volumedetect", "-f", "null", "-"])
    return float(err.split("mean_volume:")[1].split("dB")[0])


@needs_ffmpeg
def test_real_sound_files(tmp_path):
    clip, voice = tmp_path / "a.mp4", tmp_path / "v.webm"
    ffmpeg.run(["-f", "lavfi", "-i", "testsrc2=size=320x568:rate=30:duration=3", "-f", "lavfi", "-i",
                "sine=frequency=220:duration=3", "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(clip)])
    ffmpeg.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-c:a", "libopus", str(voice)])
    ffmpeg.clip_wav(str(clip), str(tmp_path / "same.wav"), 1.0)
    ffmpeg.clip_wav(str(clip), str(tmp_path / "duck.wav"), pipeline.DUCK)
    assert _volume(tmp_path / "same.wav") - _volume(tmp_path / "duck.wav") == pytest.approx(12, abs=0.5)
    assert ffmpeg.probe(str(tmp_path / "duck.wav"))["duration"] == pytest.approx(3, abs=0.1)
    ffmpeg.clip_wav(str(clip), str(tmp_path / "loud.wav"), 2.0)
    ffmpeg.voice_wav(str(voice), str(tmp_path / "voice.wav"), 1.0, 2.5)
    assert ffmpeg.probe(str(tmp_path / "voice.wav"))["duration"] == pytest.approx(2.5, abs=0.05)


@needs_ffmpeg
def test_real_finished_video(tmp_path):
    raw, out = tmp_path / "raw.mp4", tmp_path / "out.mp4"
    ffmpeg.run(["-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=2", "-f", "lavfi", "-i",
                "sine=frequency=220:duration=2", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(raw)])
    info = ffmpeg.check_video(str(raw))
    assert (info["width"], info["height"], info["hasAudio"]) == (1080, 1920, True)
    ffmpeg.master(str(raw), str(out), True)

    def picture(path):
        return ffmpeg.run(["-i", str(path), "-map", "0:v", "-c", "copy", "-f", "framemd5", str(tmp_path / "md5")]) \
            and [line.split(",")[-1] for line in (tmp_path / "md5").read_text().splitlines() if line[0] != "#"]
    assert picture(raw) == picture(out)
    data = out.read_bytes()
    assert data.index(b"moov") < data.index(b"mdat")
    ffmpeg.poster(str(out), 2.0, str(tmp_path / "p.jpg"))
    assert os.path.getsize(tmp_path / "p.jpg") > 1000

    (tmp_path / "cut.mp4").write_bytes(raw.read_bytes()[:60_000])
    (tmp_path / "list.mp4").write_text("#EXTM3U\n#EXTINF:1,\nfile:///etc/passwd\n")
    for bad in ("cut.mp4", "list.mp4"):
        with pytest.raises(ffmpeg.FfmpegError):
            ffmpeg.check_video(str(tmp_path / bad))
