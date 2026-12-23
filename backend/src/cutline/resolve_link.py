"""The link to DaVinci Resolve on the person's own computer: pairing, status and the job queue.

Cutline Link (the helper next to Resolve) signs in with a link token and asks for work. See docs/RESOLVE.md.
Everything lives in the one DynamoDB table:

- USER#<uid> / RESOLVE      the paired computer, the hash of its token, and what it last reported
- LINK#<sha256> / LINK      token hash -> account. Only valid while RESOLVE holds the same hash
- PAIR#<sha256> / PAIR      pairing code hash -> account, 10 minutes, one use
- USER#<uid> / PAIRING      the hash of the account's current code, so a new code replaces the old one
- USER#<uid> / NOPAIR       the account was turned off or removed: no pairing while its sign-in still works
- USER#<uid> / JOB#<id>     one video to build

Codes and jobs change hands with conditional writes, so two requests can never both win.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from datetime import datetime, timezone

from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from . import common as c
from . import store

log = logging.getLogger(__name__)

CODE_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_SECONDS = 600
BLOCK_SECONDS = 2 * 3600       # longer than a sign-in lasts after an account is turned off (60 minutes)
OFFLINE_SECONDS = 45
LEASE_SECONDS = 180
MAX_LOSSES = 3
DONE_TTL = 24 * 3600          # a finished job is remembered this long, so a repeated report is harmless
FAST_POLL_SECONDS = 3600      # after work starts, the helper asks often for at most this long
URL_SECONDS = 6 * 3600
OPEN = ("queued", "leased")
SYSTEMS = ("mac", "windows", "linux")
STEPS = ("opening", "downloading", "building", "rendering", "uploading")
LOST = ("Your computer stopped working on this video three times. Restart DaVinci Resolve, then try again.")


class NotLinked(Exception):
    """The link token is wrong, or the person removed or replaced this computer."""


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def _resolve_key(uid: str) -> dict:
    return {"pk": f"USER#{uid}", "sk": "RESOLVE"}


def _link_key(digest: str) -> dict:
    return {"pk": f"LINK#{digest}", "sk": "LINK"}


def _pair_key(digest: str) -> dict:
    return {"pk": f"PAIR#{digest}", "sk": "PAIR"}


def _pairing_key(uid: str) -> dict:
    return {"pk": f"USER#{uid}", "sk": "PAIRING"}


def _block_key(uid: str) -> dict:
    return {"pk": f"USER#{uid}", "sk": "NOPAIR"}


def _job_key(uid: str, job_id: str) -> dict:
    return {"pk": f"USER#{uid}", "sk": f"JOB#{job_id}"}


def _get(key: dict) -> dict | None:
    # Strongly consistent: a removed computer stops working at once.
    item = c.table().get_item(Key=key, ConsistentRead=True).get("Item")
    return c.from_ddb(item) if item else None


def _change(key: dict, condition: str, values: dict, sets: dict, removes: tuple = ()) -> dict | None:
    """Updates one item if the condition holds. Returns the new item, or None when it does not hold."""
    expr = "SET " + ", ".join(f"#{k} = :{k}" for k in sets)
    names = {f"#{k}": k for k in (*sets, *removes)}
    if removes:
        expr += " REMOVE " + ", ".join(f"#{k}" for k in removes)
    for k in re.findall(r"#(\w+)", condition):
        names[f"#{k}"] = k
    try:
        res = c.table().update_item(
            Key=key, UpdateExpression=expr, ConditionExpression=condition, ExpressionAttributeNames=names,
            ExpressionAttributeValues=c.to_ddb({f":{k}": v for k, v in sets.items()} | values),
            ReturnValues="ALL_NEW")
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return None
        raise
    return c.from_ddb(res["Attributes"])


def _text(v, limit: int = 200) -> str | None:
    """One line of plain text from the helper, or None."""
    if not isinstance(v, (str, int, float)) or isinstance(v, bool):
        return None
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(v)).split())[:limit] or None


# ---- pairing -------------------------------------------------------------------------------------

def _drop_code(uid: str) -> None:
    """Makes the account's current pairing code worthless."""
    old = c.table().delete_item(Key=_pairing_key(uid), ReturnValues="ALL_OLD").get("Attributes")
    if old:
        c.table().delete_item(Key=_pair_key(old["hash"]))


def _blocked(uid: str) -> bool:
    item = _get(_block_key(uid))
    return bool(item) and item["ttl"] > time.time()


def block(uid: str) -> None:
    """The account was turned off or removed: its computer stops now, and it can't connect one again."""
    c.table().put_item(Item={**_block_key(uid), "ttl": int(time.time()) + BLOCK_SECONDS})
    forget(uid)


def unblock(uid: str) -> None:
    c.table().delete_item(Key=_block_key(uid))


def start_pairing(uid: str) -> dict:
    if _blocked(uid):
        raise NotLinked()
    code = "".join(secrets.choice(CODE_CHARS) for _ in range(8))
    digest, expires = _hash(code), int(time.time()) + CODE_SECONDS
    _drop_code(uid)
    c.table().put_item(Item={**_pair_key(digest), "uid": uid, "expiresAt": expires, "ttl": expires})
    c.table().put_item(Item={**_pairing_key(uid), "hash": digest, "ttl": expires})
    return {"code": f"{code[:4]}-{code[4:]}",
            "expiresAt": datetime.fromtimestamp(expires, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def pair(body: dict) -> dict:
    """The helper trades a code for a link token. Raises ValueError when the code does not work."""
    code = re.sub(r"[^A-Z0-9]", "", str(body.get("code") or "").upper())
    system = body.get("os")
    if system not in SYSTEMS:
        raise ValueError("This computer's system is not supported.")
    bad = ValueError("That code is wrong or has expired. Get a new one in Cutline.")
    if len(code) != 8:
        raise bad
    try:  # deleting the code is what uses it: only one request can do that
        res = c.table().delete_item(Key=_pair_key(_hash(code)), ConditionExpression="attribute_exists(pk)",
                                    ReturnValues="ALL_OLD")
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise bad from None
        raise
    found = c.from_ddb(res["Attributes"])
    if found["expiresAt"] <= time.time():  # DynamoDB removes expired items late
        raise bad
    uid, token = found["uid"], secrets.token_urlsafe(32)
    if _blocked(uid):
        raise bad
    digest, now = _hash(token), int(time.time())
    c.table().put_item(Item={**_link_key(digest), "uid": uid, "createdAt": c.now_iso()})
    old = c.table().put_item(ReturnValues="ALL_OLD", Item={
        **_resolve_key(uid), "tokenHash": digest, "machine": _text(body.get("machine"), 80) or "Your computer",
        "os": system, "helperVersion": _text(body.get("version"), 40), "connectedAt": c.now_iso(),
        "seenAt": now, "lastSeenAt": c.now_iso(), "fastUntil": now + FAST_POLL_SECONDS,
        "state": {"ready": False, "version": None, "problem": "Checking DaVinci Resolve on your computer."},
    }).get("Attributes")
    if old:
        c.table().delete_item(Key=_link_key(old["tokenHash"]))
    c.table().delete_item(Key=_pairing_key(uid))
    _release_jobs(uid)
    return {"token": token}


def disconnect(uid: str) -> dict:
    _drop_code(uid)
    old = c.table().delete_item(Key=_resolve_key(uid), ReturnValues="ALL_OLD").get("Attributes")
    if old:
        c.table().delete_item(Key=_link_key(old["tokenHash"]))
    _release_jobs(uid)
    return connection(uid)


def forget(uid: str) -> None:
    """Removes a person's computer and codes for good. Their jobs go with the rest of their data."""
    _drop_code(uid)
    link = c.table().delete_item(Key=_resolve_key(uid), ReturnValues="ALL_OLD").get("Attributes")
    if link:
        c.table().delete_item(Key=_link_key(link["tokenHash"]))


# ---- status --------------------------------------------------------------------------------------

def is_linked(uid: str) -> bool:
    return _get(_resolve_key(uid)) is not None


def connection(uid: str) -> dict:
    """The ResolveConnection shape from docs/RESOLVE.md."""
    r = _get(_resolve_key(uid))
    if not r:
        return {"status": "not_connected", "machine": None, "os": None, "resolveVersion": None, "problem": None,
                "connectedAt": None, "lastSeenAt": None}
    state, problem = r.get("state") or {}, None
    if time.time() - r.get("seenAt", 0) > OFFLINE_SECONDS:
        status = "offline"
    elif state.get("ready"):
        status = "connected"
    else:
        status = "needs_attention"
        problem = state.get("problem") or "Open DaVinci Resolve Studio on your computer."
    return {"status": status, "machine": r.get("machine"), "os": r.get("os"),
            "resolveVersion": state.get("version"), "problem": problem,
            "connectedAt": r.get("connectedAt"), "lastSeenAt": r.get("lastSeenAt")}


def hurry(uid: str) -> None:
    """Work has started: the helper asks for it every few seconds instead of every 10."""
    _change(_resolve_key(uid), "attribute_exists(pk)", {}, {"fastUntil": int(time.time()) + FAST_POLL_SECONDS})


def relax(uid: str) -> None:
    _change(_resolve_key(uid), "attribute_exists(pk)", {}, {"fastUntil": 0})


def authenticate(header: str | None) -> tuple[str, dict]:
    """(account, its RESOLVE item) for an Authorization header. Raises NotLinked."""
    m = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{20,200})", (header or "").strip(), re.I)
    if not m:
        raise NotLinked()
    digest = _hash(m[1])
    link = _get(_link_key(digest))
    current = _get(_resolve_key(link["uid"])) if link else None
    if not current or not hmac.compare_digest(str(current.get("tokenHash")), digest):
        raise NotLinked()
    return link["uid"], current


def _seen(uid: str, current: dict, **fields) -> None:
    """Notes that the helper is there. Fails when the computer was removed in the meantime."""
    if not _change(_resolve_key(uid), "#tokenHash = :token_", {":token_": current["tokenHash"]},
                   {"seenAt": int(time.time()), "lastSeenAt": c.now_iso(), **fields}):
        raise NotLinked()


# ---- the queue -----------------------------------------------------------------------------------

def add_job(uid: str, job: dict) -> None:
    """Queues a job. The project must already carry its id (jobId), or it is not handed out."""
    c.table().put_item(Item=c.to_ddb({**_job_key(uid, job["id"]), **job, "status": "queued",
                                      "createdAt": time.time(), "leaseUntil": 0, "losses": 0}))


def get_job(uid: str, job_id: str) -> dict | None:
    return _get(_job_key(uid, job_id))


def _jobs(uid: str) -> list[dict]:
    items, kwargs = [], {"KeyConditionExpression": Key("pk").eq(f"USER#{uid}") & Key("sk").begins_with("JOB#"),
                         "ConsistentRead": True}
    while True:
        res = c.table().query(**kwargs)
        items += [c.from_ddb(i) for i in res["Items"]]
        if "LastEvaluatedKey" not in res:
            return sorted(items, key=lambda j: j["createdAt"])
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def _close(uid: str, job_id: str, status: str, **fields) -> dict | None:
    """Ends an open job. Returns None when it was already over."""
    return _change(_job_key(uid, job_id), "#status IN (:queued_, :leased_)",
                   {":queued_": "queued", ":leased_": "leased"},
                   {"status": status, "ttl": int(time.time()) + DONE_TTL, **fields},
                   ("edl", "ops", "clips", "voiceoverKey"))


def cancel_job(uid: str, job_id: str | None) -> None:
    if job_id:
        _close(uid, job_id, "cancelled")


def delete_jobs(uid: str, project_id: str) -> None:
    for job in _jobs(uid):
        if job["projectId"] == project_id:
            c.table().delete_item(Key=_job_key(uid, job["id"]))


def _release_jobs(uid: str) -> None:
    """The computer that had these jobs is gone: the next one may take them at once."""
    for job in _jobs(uid):
        if job["status"] == "leased" and _change(_job_key(uid, job["id"]), "#status = :leased_",
                                                 {":leased_": "leased"}, {"status": "queued", "leaseUntil": 0}):
            _back_to_waiting(uid, job)


def _back_to_waiting(uid: str, job: dict) -> None:
    try:
        store.update_run(uid, job["projectId"], job.get("runId"), stage="waiting", progress=None)
    except store.Replaced:
        pass


def _is_current(uid: str, job: dict) -> dict | None:
    """The project, when it still waits for exactly this job."""
    p = store.get(uid, job["projectId"])
    ok = p and p.get("status") == "processing" and p.get("jobId") == job["id"] and p.get("runId") == job.get("runId")
    return p if ok else None


def check_lease(uid: str, job: dict) -> dict | None:
    """Puts a job whose lease ran out back in the queue. The third time, the job fails.

    Returns the job as it is now, or None when it is over."""
    now = time.time()
    if job["status"] != "leased" or job["leaseUntil"] > now:
        return job if job["status"] in OPEN else None
    losses = int(job.get("losses") or 0) + 1
    held, values = "#status = :leased_ AND #leaseUntil = :lease_", {":leased_": "leased", ":lease_": job["leaseUntil"]}
    if losses >= MAX_LOSSES:
        if _change(_job_key(uid, job["id"]), held, values, {"status": "failed", "losses": losses,
                                                            "ttl": int(now) + DONE_TTL}):
            _fail_project(uid, job, LOST)
        return None
    back = _change(_job_key(uid, job["id"]), held, values, {"status": "queued", "leaseUntil": 0, "losses": losses})
    if back:
        _back_to_waiting(uid, job)
    return back  # None: someone else just dealt with it


def is_open(uid: str, p: dict) -> bool:
    """True while the project's job waits for, or is on, the person's computer. Also notices lost leases."""
    job = get_job(uid, p["jobId"]) if p.get("jobId") else None
    return bool(job and check_lease(uid, job))


def _fail_project(uid: str, job: dict, error: str) -> None:
    try:
        store.end_run(uid, job["projectId"], job.get("runId"), error)
        relax(uid)
    except store.Replaced:
        pass


def next_job(uid: str, current: dict, body: dict) -> dict:
    raw = body.get("resolve") if isinstance(body.get("resolve"), dict) else {}
    state = {k: bool(raw.get(k)) for k in ("installed", "running", "ready")}
    state["studio"] = raw["studio"] if isinstance(raw.get("studio"), bool) else None
    state |= {"version": _text(raw.get("version"), 40), "problem": _text(raw.get("problem"), 300)}
    _seen(uid, current, state=state, helperVersion=_text(body.get("version"), 40))
    # The helper opens a closed Resolve by itself. Anything else that is wrong needs the person first.
    able = state["ready"] or (state["installed"] and not state["running"])
    poll = 3 if current.get("fastUntil", 0) > time.time() else 10
    for job in _jobs(uid):
        job = check_lease(uid, job)
        if not job or job["status"] != "queued":
            continue
        project = _is_current(uid, job)
        if not project:
            _close(uid, job["id"], "cancelled")
            continue
        if not able:
            continue
        mine = _change(_job_key(uid, job["id"]), "#status = :queued_", {":queued_": "queued"},
                       {"status": "leased", "leaseUntil": time.time() + LEASE_SECONDS})
        if not mine:
            continue
        try:
            store.update_run(uid, job["projectId"], job.get("runId"), stage="building", progress=0)
        except store.Replaced:
            _close(uid, job["id"], "cancelled")
            continue
        return {"job": hand_out(mine), "pollSeconds": 3}
    return {"job": None, "pollSeconds": poll}


def hand_out(job: dict) -> dict:
    """The Job shape from docs/RESOLVE.md, with links signed now."""
    def get(key):
        return c.presign_get(key, expires=URL_SECONDS) if key else None
    return {
        "id": job["id"], "projectId": job["projectId"], "title": job["title"],
        "edl": job["edl"], "ops": job.get("ops") or [],
        "clips": [{"id": cl["id"], "filename": cl["filename"], "ext": cl["ext"], "url": get(cl["key"]),
                   "width": cl.get("width"), "height": cl.get("height"), "duration": cl.get("duration"),
                   "hasAudio": bool(cl.get("hasAudio")), "audioUrl": get(cl.get("audioKey"))}
                  for cl in job["clips"]],
        "voiceover": {"url": get(job["voiceoverKey"])} if job.get("voiceoverKey") else None,
        "upload": {"url": c.presign_put(job["uploadKey"], "video/mp4", expires=URL_SECONDS),
                   "contentType": "video/mp4"},
    }


# Opening, downloading and building are one stage for the person, so their share of it only moves forward.
_SHARE = {"opening": (0, 5), "downloading": (5, 45), "building": (50, 50)}


def progress(uid: str, current: dict, job_id: str, body: dict) -> dict:
    _seen(uid, current)
    step, percent = body.get("step"), body.get("percent")
    if step not in STEPS:
        raise ValueError("Unknown step.")
    percent = float(percent) if isinstance(percent, (int, float)) and not isinstance(percent, bool) else 0.0
    percent = min(100.0, max(0.0, percent)) if percent == percent else 0.0
    job = get_job(uid, job_id)
    if not job or job["status"] not in OPEN or not _is_current(uid, job):
        cancel_job(uid, job_id if job else None)
        return {"cancelled": True}
    # A job that went back in the queue while the computer slept is simply taken up again.
    if not _change(_job_key(uid, job_id), "#status IN (:queued_, :leased_)",
                   {":queued_": "queued", ":leased_": "leased"},
                   {"status": "leased", "leaseUntil": time.time() + LEASE_SECONDS}):
        return {"cancelled": True}
    start, share = _SHARE.get(step, (0, 100))
    try:
        store.update_run(uid, job["projectId"], job.get("runId"), stage="building" if step in _SHARE else step,
                         progress=round(start + share * percent / 100))
    except store.Replaced:
        cancel_job(uid, job_id)
        return {"cancelled": True}
    return {"cancelled": False}


def _results(raw) -> list[dict]:
    out = []
    for r in (raw if isinstance(raw, list) else [])[:60]:
        if isinstance(r, dict) and isinstance(r.get("index"), int):
            out.append({"index": r["index"], "ok": r.get("ok") is True, "error": _text(r.get("error"))})
    return out


def done(uid: str, current: dict, job_id: str, body: dict) -> dict:
    """The video is uploaded: start the check. Late reports of cancelled or replaced jobs are ignored."""
    _seen(uid, current)
    job = get_job(uid, job_id)
    if not job or job["status"] not in (*OPEN, "done") or not _is_current(uid, job):
        cancel_job(uid, job_id if job else None)
        return {"ok": True}
    if job["status"] != "done":
        warnings = body.get("warnings") if isinstance(body.get("warnings"), list) else []
        result = {"warnings": [w for w in (_text(x, 300) for x in warnings[:20]) if w],
                  "ops": _results(body.get("ops")), "resolveVersion": _text(body.get("resolveVersion"), 40)}
        if not _close(uid, job_id, "done", result=result):
            return {"ok": True}
        try:
            store.update_run(uid, job["projectId"], job.get("runId"), stage="checking", progress=None)
        except store.Replaced:
            return {"ok": True}
    # The name is fixed per job, so a repeated report starts the check when the first try could not, and
    # never starts it twice.
    try:
        c.sfn().start_execution(
            stateMachineArn=c.STATE_MACHINE_ARN, name=f"{job_id}-finish",
            input=json.dumps({"userId": uid, "projectId": job["projectId"], "runId": job.get("runId"),
                              "mode": "finish", "jobId": job_id}))
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") != "ExecutionAlreadyExists":
            raise
    return {"ok": True}


def failed(uid: str, current: dict, job_id: str, body: dict) -> dict:
    _seen(uid, current)
    job = get_job(uid, job_id)
    if job and _close(uid, job_id, "failed"):
        _fail_project(uid, job, _text(body.get("error"), 300) or "DaVinci Resolve could not make this video.")
    return {"ok": True}
