"""HTTP API Lambda (API Gateway HTTP API, payload v2, Cognito JWT authorizer). See docs/API.md."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import urllib.parse
from datetime import datetime, timezone

from . import common as c
from . import ai, platforms, resolve_link, social, store, users
from .edl import EdlError, normalize

log = logging.getLogger()
log.setLevel(logging.INFO)

VIDEO_TYPES = re.compile(r"^video/[\w.+-]+$")
AUDIO_TYPES = {"audio/webm", "audio/mp4", "audio/mpeg", "audio/wav", "audio/x-wav", "audio/ogg"}
MAX_CLIP_BYTES = 4 * 1024 ** 3
MAX_CLIPS = 40
MAX_BRIEF = 1500
MAX_PROMPT = 2000
MAX_REFERENCE_BYTES = 1024 ** 3


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _resp(status: int, body) -> dict:
    return {"statusCode": status, "headers": {"content-type": "application/json", "cache-control": "no-store"},
            "body": json.dumps(body)}


def _body(event) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        data = json.loads(raw)
    except ValueError:
        raise HttpError(400, "The request was not valid JSON.")
    if not isinstance(data, dict):
        raise HttpError(400, "The request was not valid JSON.")
    return data


def _project(uid: str, pid: str) -> dict:
    p = store.get(uid, pid)
    if not p:
        raise HttpError(404, "This video no longer exists.")
    return p


STALE_SECONDS = 75 * 60


def _stale(p: dict) -> bool:
    age = datetime.now(timezone.utc) - datetime.fromisoformat(p["updatedAt"].replace("Z", "+00:00"))
    return age.total_seconds() >= STALE_SECONDS


def _not_busy(uid: str, p: dict) -> None:
    if p["status"] != "processing":
        return
    # The pipeline times out after an hour; a project stuck longer than that is treated as failed. A job that
    # waits for the person's computer may wait for days.
    if not _stale(p) or resolve_link.is_open(uid, p):
        raise HttpError(409, "The video is still being made. Wait until it is finished.")


def _needs_resolve(uid: str) -> None:
    if not resolve_link.is_linked(uid):
        raise HttpError(409, "Connect DaVinci Resolve first.")


def _start(uid: str, p: dict, mode: str, stage: str, **fields) -> dict:
    p = store.begin(uid, p, mode, stage, **fields)
    try:
        resolve_link.hurry(uid)
        c.sfn().start_execution(
            stateMachineArn=c.STATE_MACHINE_ARN,
            name=f"{p['id']}-{mode}-{c.new_id()}",
            input=json.dumps({"userId": uid, "projectId": p["id"], "mode": mode, "runId": p["runId"]}),
        )
    except Exception:
        store.end_run(uid, p["id"], p["runId"], "Something went wrong. Please try again.")
        raise
    return p


# ---- handlers -------------------------------------------------------------------------------------

def list_projects(uid, _e):
    return {"projects": [store.public(p) for p in store.list_for(uid)]}


def create_project(uid, e):
    title = str(_body(e).get("title") or "").strip() or "Untitled video"
    return store.public(store.create(uid, title))


def get_project(uid, _e, pid):
    p = _project(uid, pid)
    if p["status"] == "processing" and p.get("jobId"):
        # A computer that went silent halfway: show the video as waiting again (or failed) instead of stuck.
        resolve_link.is_open(uid, p)
        p = _project(uid, pid)
    return store.public(p)


def patch_project(uid, e, pid):
    _project(uid, pid)
    b = _body(e)
    fields = {}
    if "title" in b:
        title = str(b.get("title") or "").strip()
        if not title:
            raise HttpError(400, "Give the video a name.")
        fields["title"] = title[:120]
    if "brief" in b:
        brief = str(b.get("brief") or "").strip()
        if len(brief) > MAX_BRIEF:
            raise HttpError(400, f"Keep the description under {MAX_BRIEF} characters.")
        fields["brief"] = brief
    if not fields:
        raise HttpError(400, "Nothing to change.")
    return store.public(store.update(uid, pid, **fields))


def delete_project(uid, _e, pid):
    """Also works while the video is being made: that work is stopped first, since it can wait for days."""
    p = _project(uid, pid)
    # Posting reads the video file, so it has to finish first. A post stuck for over an hour never will.
    if any(x["status"] in ("queued", "publishing") for x in p.get("publications") or []) and not _stale(p):
        raise HttpError(409, "This video is being posted right now. Delete it when that is done.")
    if p["status"] == "processing":
        cancel(uid, _e, pid)
    store.delete(uid, pid)
    return {"ok": True}


def add_clip(uid, e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    b = _body(e)
    ctype = str(b.get("contentType") or "")
    if not VIDEO_TYPES.match(ctype):
        raise HttpError(400, "Only video files can be added.")
    if int(b.get("size") or 0) > MAX_CLIP_BYTES:
        raise HttpError(400, "That clip is larger than 4 GB.")
    if len(p["clips"]) >= MAX_CLIPS:
        raise HttpError(400, f"A video can have at most {MAX_CLIPS} clips.")
    filename = os.path.basename(str(b.get("filename") or "clip"))[:120]
    ext = os.path.splitext(filename)[1].lower()
    ext = ext if re.fullmatch(r"\.[a-z0-9]{1,5}", ext) else ".mp4"
    cid = c.new_id()
    key = f"{store.media_prefix(uid, pid)}/clips/{cid}{ext}"
    clip = {"id": cid, "filename": filename, "order": max([x["order"] for x in p["clips"]], default=-1) + 1,
            "status": "pending", "duration": None, "key": key, "contentType": ctype}
    store.update(uid, pid, clips=p["clips"] + [clip])
    public_clip = {k: clip[k] for k in ("id", "filename", "order", "status", "duration")} | {"url": None}
    return {"clip": public_clip, "uploadUrl": c.presign_put(key, ctype)}


def complete_clip(uid, e, pid, cid):
    p = _project(uid, pid)
    clip = next((x for x in p["clips"] if x["id"] == cid), None)
    if not clip:
        raise HttpError(404, "That clip is gone.")
    try:
        c.s3().head_object(Bucket=c.MEDIA_BUCKET, Key=clip["key"])
    except Exception:  # noqa: BLE001
        raise HttpError(400, "The upload did not finish. Try adding the clip again.")
    clip["status"] = "uploaded"
    dur = _body(e).get("duration")
    if isinstance(dur, (int, float)) and 0 < dur < 3600:
        clip["duration"] = round(float(dur), 3)
    return store.public(store.update(uid, pid, clips=p["clips"]))


def order_clips(uid, e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    ids = _body(e).get("clipIds") or []
    by_id = {x["id"]: x for x in p["clips"]}
    if sorted(ids) != sorted(by_id):
        raise HttpError(400, "The clip list is out of date. Reload and try again.")
    for i, cid in enumerate(ids):
        by_id[cid]["order"] = i
    return store.public(store.update(uid, pid, clips=[by_id[i] for i in ids]))


def delete_clip(uid, _e, pid, cid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    clip = next((x for x in p["clips"] if x["id"] == cid), None)
    if clip:
        c.s3().delete_object(Bucket=c.MEDIA_BUCKET, Key=clip["key"])
    rest = sorted([x for x in p["clips"] if x["id"] != cid], key=lambda x: x["order"])
    for i, x in enumerate(rest):
        x["order"] = i
    return store.public(store.update(uid, pid, clips=rest))


def reference_upload(uid, e, pid):
    """A video the edit should look like. One per project; a new one replaces the old."""
    p = _project(uid, pid)
    _not_busy(uid, p)
    b = _body(e)
    ctype = str(b.get("contentType") or "")
    if not VIDEO_TYPES.match(ctype):
        raise HttpError(400, "The example has to be a video, like MOV or MP4.")
    if int(b.get("size") or 0) > MAX_REFERENCE_BYTES:
        raise HttpError(400, "That example video is larger than 1 GB. A short clip is enough.")
    filename = os.path.basename(str(b.get("filename") or "example"))[:120]
    ext = os.path.splitext(filename)[1].lower()
    ext = ext if re.fullmatch(r"\.[a-z0-9]{1,5}", ext) else ".mp4"
    key = f"{store.media_prefix(uid, pid)}/reference/{c.new_id()}{ext}"
    store.update(uid, pid, pendingReference={"key": key, "filename": filename})
    return {"uploadUrl": c.presign_put(key, ctype)}


def reference_complete(uid, e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    pending = p.get("pendingReference")
    if not pending:
        raise HttpError(400, "Add the example video again.")
    try:
        c.s3().head_object(Bucket=c.MEDIA_BUCKET, Key=pending["key"])
    except Exception:  # noqa: BLE001
        raise HttpError(400, "The upload did not finish. Try adding the example again.")
    old = p.get("reference")
    ref = {**pending, "uploadedAt": c.now_iso()}
    dur = _body(e).get("duration")
    if isinstance(dur, (int, float)) and 0 < dur < 3600:
        ref["duration"] = round(float(dur), 3)
    p = store.update(uid, pid, reference=ref, pendingReference=None)
    if old and old.get("key") != ref["key"]:
        c.s3().delete_object(Bucket=c.MEDIA_BUCKET, Key=old["key"])
    return store.public(p)


def reference_delete(uid, _e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    if p.get("reference"):
        c.s3().delete_object(Bucket=c.MEDIA_BUCKET, Key=p["reference"]["key"])
    return store.public(store.update(uid, pid, reference=None))


def generate(uid, _e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    if not any(x["status"] == "uploaded" for x in p["clips"]):
        raise HttpError(400, "Add at least one clip first.")
    _needs_resolve(uid)
    return store.public(_start(uid, p, "generate", "transcribing"))


def save_edl(uid, e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    durations = {x["id"]: x.get("duration") for x in p["clips"] if x["status"] == "uploaded"}
    try:
        edl = normalize(_body(e).get("edl"), durations)
    except EdlError as err:
        raise HttpError(400, str(err))
    # The owner's changes to someone else's video are not that person's taste, so learning skips them.
    acting = bool((e.get("headers") or {}).get(ACT_AS_HEADER))
    return store.public(store.update(uid, pid, edl=edl, **({} if acting else {"userEdited": True})))


def render_now(uid, _e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    if not p.get("edl"):
        raise HttpError(400, "Make the video first.")
    _needs_resolve(uid)
    return store.public(_start(uid, p, "render", "waiting"))


def prompt(uid, e, pid):
    """Change the finished edit in plain words: the AI edits, DaVinci Resolve builds it again."""
    p = _project(uid, pid)
    _not_busy(uid, p)
    text = str(_body(e).get("text") or "").strip()
    if not text:
        raise HttpError(400, "Type what you want to change.")
    if len(text) > MAX_PROMPT:
        raise HttpError(400, f"Keep the request under {MAX_PROMPT} characters.")
    if not p.get("edl"):
        raise HttpError(400, "Make the video first.")
    _needs_resolve(uid)
    return store.public(_start(uid, p, "prompt", "planning",
                               messages=store.with_message(p, store.message("user", text))))


def cancel(uid, _e, pid):
    p = _project(uid, pid)
    if p["status"] != "processing":
        return store.public(p)
    try:
        done = store.end_run(uid, pid, p.get("runId"), cancelled=True)
    except store.Replaced:  # it finished, or failed, a moment before
        return store.public(_project(uid, pid))
    resolve_link.cancel_job(uid, p.get("jobId"))
    resolve_link.relax(uid)
    return store.public(done)


def voiceover_upload(uid, e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    ctype = str(_body(e).get("contentType") or "").split(";")[0].strip()
    if ctype not in AUDIO_TYPES:
        raise HttpError(400, "That recording format is not supported.")
    key = f"{store.media_prefix(uid, pid)}/voiceover/{c.new_id()}"
    store.update(uid, pid, pendingVoiceover={"key": key})
    return {"uploadUrl": c.presign_put(key, ctype)}


def voiceover_complete(uid, _e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    pending = p.get("pendingVoiceover")
    if not pending or not p.get("edl"):
        raise HttpError(400, "Record the voiceover first.")
    _needs_resolve(uid)
    p = store.update(uid, pid, voiceover=pending, pendingVoiceover=None)
    return store.public(_start(uid, p, "voiceover", "voiceover"))


def voiceover_delete(uid, _e, pid):
    p = _project(uid, pid)
    _not_busy(uid, p)
    p = store.update(uid, pid, voiceover=None)
    if p.get("edl") and resolve_link.is_linked(uid):
        p = _start(uid, p, "render", "waiting")
    return store.public(p)


def resolve_status(uid, _e):
    return resolve_link.connection(uid)


def resolve_pair(uid, _e):
    try:
        return resolve_link.start_pairing(uid)
    except resolve_link.NotLinked:
        raise HttpError(403, "This account is turned off.") from None


def resolve_disconnect(uid, _e):
    return resolve_link.disconnect(uid)


def _origin() -> str:
    return os.environ.get("APP_ORIGIN", "")


def _redirect_uri(platform: str) -> str:
    return f"{_origin()}/api/oauth/{platform}/callback"


def _platform(name: str) -> str:
    if name not in platforms.PLATFORMS:
        raise HttpError(404, "Unknown platform.")
    return name


def connections(uid, _e):
    return {"connections": social.list_connections(uid)}


def connect_start(uid, _e, platform):
    try:
        return {"authorizeUrl": social.start_login(uid, _platform(platform), _redirect_uri(platform))}
    except ValueError as err:
        raise HttpError(400, str(err))


def disconnect(uid, _e, platform):
    social.delete_conn(uid, platforms.PROVIDER[_platform(platform)])
    return {"connections": social.list_connections(uid)}


def publish(uid, e, pid):
    p = _project(uid, pid)
    if not p.get("render"):
        raise HttpError(400, "Make the video first.")
    b = _body(e)
    wanted = [x for x in dict.fromkeys(b.get("platforms") or []) if x in platforms.PLATFORMS]
    if not wanted:
        raise HttpError(400, "Pick at least one place to post.")
    connected = {x["platform"] for x in social.list_connections(uid) if x["status"] == "connected"}
    missing = [x for x in wanted if x not in connected]
    if missing:
        raise HttpError(400, f"Connect {', '.join(m.title() for m in missing)} in Settings first.")
    busy = [x["platform"] for x in (p.get("publications") or []) if x["status"] in ("queued", "publishing")]
    if set(busy) & set(wanted):
        raise HttpError(409, "That video is already being posted.")
    caption = str(b.get("caption") or "")[:2200]
    return store.public(social.queue_publish(uid, p, wanted, caption))


def stats(uid, _e):
    return social.stats_for(uid)


def insights(uid, _e):
    return social.insights(uid)


# ---- account and user management (owner only) ------------------------------------------------------

def _email(e) -> str:
    return str(e["requestContext"]["authorizer"]["jwt"]["claims"].get("email") or "").lower()


def _caller_is_owner(e) -> bool:
    """Owner only with a verified email: someone who changes their own email to a different casing of the
    owner's gets an unverified address, and proving it would need a code sent to the owner's inbox."""
    claims = e["requestContext"]["authorizer"]["jwt"]["claims"]
    return str(claims.get("email_verified", "")).lower() == "true" and users.is_owner(_email(e))


def _owner_only(e) -> None:
    if not _caller_is_owner(e):
        raise HttpError(403, "Only the owner can manage users.")


def _user_call(fn, *args):
    try:
        return fn(*args)
    except ValueError as err:
        raise HttpError(400, str(err))
    except LookupError as err:
        raise HttpError(404, str(err))


def models(uid, _e):
    return ai.models_for(uid)


def select_model(uid, e):
    try:
        ai.set_user_model(uid, str(_body(e).get("model") or ""))
    except ValueError as err:
        raise HttpError(400, str(err))
    return ai.models_for(uid)


def me(_uid, e):
    email = _email(e)
    return {"email": email, "role": "owner" if _caller_is_owner(e) else "user"}


def list_users(_uid, e):
    _owner_only(e)
    return {"users": users.list_users()}


def add_user(_uid, e):
    _owner_only(e)
    body = _body(e)
    return _user_call(users.invite, body.get("email"), body.get("name"))


def update_user(_uid, e, email):
    """Rename a person and/or turn their account on or off."""
    _owner_only(e)
    body, email = _body(e), urllib.parse.unquote(email)
    if "name" not in body and "enabled" not in body:
        raise HttpError(400, "Nothing to change.")
    row = None
    if "name" in body:
        row = _user_call(users.rename, email, body["name"])
    if "enabled" in body:
        if not isinstance(body["enabled"], bool):
            raise HttpError(400, "Say whether the account should be on or off.")
        row = _user_call(users.set_enabled, email, body["enabled"])
    return row


def resend_invite(_uid, e, email):
    _owner_only(e)
    return _user_call(users.resend, urllib.parse.unquote(email))


def delete_user(_uid, e, email):
    _owner_only(e)
    _user_call(users.remove, urllib.parse.unquote(email))
    return {"ok": True}


def oauth_callback(event, platform):
    """Public route: the platform sends the browser back here after login."""
    q = event.get("queryStringParameters") or {}
    target = f"{_origin()}/#/settings"
    try:
        if q.get("error") or not q.get("code") or not q.get("state"):
            raise ValueError(q.get("error_description") or "The login was cancelled.")
        done = social.finish_login(q["state"], q["code"], _redirect_uri)
        location = f"{target}?connected={done}"
    except ValueError as err:
        location = f"{target}?error={urllib.parse.quote(str(err)[:160])}"
    except Exception:  # noqa: BLE001
        log.exception("oauth callback failed for %s", platform)
        location = f"{target}?error={urllib.parse.quote('Connecting failed. Please try again.')}"
    return {"statusCode": 302, "headers": {"location": location, "cache-control": "no-store"}, "body": ""}


# The owner may work on someone else's videos by sending this header with their email. Only these
# routes accept it: posting and connected accounts would act as that person on their social accounts, and
# pairing would connect or remove their computer.
ACT_AS_HEADER = "x-cutline-as"
ACT_AS_ALLOWED = {
    "list_projects", "create_project", "get_project", "patch_project", "delete_project", "add_clip", "order_clips",
    "complete_clip", "delete_clip", "generate", "save_edl", "render_now", "voiceover_upload",
    "voiceover_complete", "voiceover_delete", "reference_upload", "reference_complete", "reference_delete",
    "stats", "insights", "prompt", "cancel", "resolve_status",
}


def _acting_uid(event, method: str, path: str, fn) -> str | None:
    """The account the owner works on, or None for the caller's own account."""
    target = str((event.get("headers") or {}).get(ACT_AS_HEADER) or "").strip().lower()
    if not target:
        return None
    caller = _email(event)
    if not _caller_is_owner(event):
        raise HttpError(403, "Only the owner can open other people's videos.")
    if target == caller:
        return None
    if fn.__name__ not in ACT_AS_ALLOWED:
        raise HttpError(403, "Switch back to your own account to do this. Posting and connected accounts "
                             "belong to the person themselves.")
    sub = _user_call(users.sub_for, target)
    log.info("owner acting as %s: %s %s", target, method, path)
    return sub


ID = r"([a-f0-9]{12})"
PLATFORM = r"(youtube|instagram|facebook|tiktok)"
ROUTES = [
    ("GET", r"/projects", list_projects),
    ("POST", r"/projects", create_project),
    ("GET", rf"/projects/{ID}", get_project),
    ("PATCH", rf"/projects/{ID}", patch_project),
    ("DELETE", rf"/projects/{ID}", delete_project),
    ("POST", rf"/projects/{ID}/clips", add_clip),
    ("PUT", rf"/projects/{ID}/clips/order", order_clips),
    ("POST", rf"/projects/{ID}/clips/{ID}/complete", complete_clip),
    ("DELETE", rf"/projects/{ID}/clips/{ID}", delete_clip),
    ("POST", rf"/projects/{ID}/reference", reference_upload),
    ("POST", rf"/projects/{ID}/reference/complete", reference_complete),
    ("DELETE", rf"/projects/{ID}/reference", reference_delete),
    ("POST", rf"/projects/{ID}/generate", generate),
    ("PUT", rf"/projects/{ID}/edl", save_edl),
    ("POST", rf"/projects/{ID}/render", render_now),
    ("POST", rf"/projects/{ID}/prompt", prompt),
    ("POST", rf"/projects/{ID}/cancel", cancel),
    ("POST", rf"/projects/{ID}/voiceover", voiceover_upload),
    ("POST", rf"/projects/{ID}/voiceover/complete", voiceover_complete),
    ("DELETE", rf"/projects/{ID}/voiceover", voiceover_delete),
    ("POST", rf"/projects/{ID}/publish", publish),
    ("GET", r"/resolve", resolve_status),
    ("POST", r"/resolve/pair", resolve_pair),
    ("DELETE", r"/resolve", resolve_disconnect),
    ("GET", r"/connections", connections),
    ("POST", rf"/connections/{PLATFORM}/start", connect_start),
    ("DELETE", rf"/connections/{PLATFORM}", disconnect),
    ("GET", r"/stats", stats),
    ("GET", r"/insights", insights),
    ("GET", r"/me", me),
    ("GET", r"/models", models),
    ("PUT", r"/models/selected", select_model),
    ("GET", r"/users", list_users),
    ("POST", r"/users", add_user),
    ("PATCH", r"/users/([^/]+)", update_user),
    ("POST", r"/users/([^/]+)/invite", resend_invite),
    ("DELETE", r"/users/([^/]+)", delete_user),
]


LINK_JOB = {"progress": resolve_link.progress, "done": resolve_link.done, "failed": resolve_link.failed}


def link_request(event, path: str) -> dict:
    """Public routes for Cutline Link, the helper next to DaVinci Resolve. It signs in with its own token."""
    if path == "/link/pair":
        try:
            return resolve_link.pair(_body(event))
        except ValueError as err:
            raise HttpError(400, str(err))
    job = re.fullmatch(rf"/link/jobs/{ID}/(progress|done|failed)", path)
    if path != "/link/next" and not job:
        raise HttpError(404, "Not found.")
    try:
        uid, current = resolve_link.authenticate((event.get("headers") or {}).get("authorization"))
        if job:
            return LINK_JOB[job[2]](uid, current, job[1], _body(event))
        return resolve_link.next_job(uid, current, _body(event))
    except resolve_link.NotLinked:
        raise HttpError(401, "This computer is not connected to Cutline any more. Connect it again in the app.")
    except ValueError as err:
        raise HttpError(400, str(err))


def handler(event, _context):
    method = event["requestContext"]["http"]["method"]
    path = re.sub(r"^/api", "", event.get("rawPath", "")).rstrip("/") or "/"
    cb = re.fullmatch(rf"/oauth/{PLATFORM}/callback", path)
    if cb and method == "GET":
        return oauth_callback(event, cb.group(1))
    try:
        if path.startswith("/link/") and method == "POST":
            return _resp(200, link_request(event, path))
        uid = event["requestContext"]["authorizer"]["jwt"]["claims"]["sub"]
        for m, pattern, fn in ROUTES:
            match = re.fullmatch(pattern, path)
            if match and m == method:
                uid = _acting_uid(event, method, path, fn) or uid
                return _resp(200, fn(uid, event, *match.groups()))
        raise HttpError(404, "Not found.")
    except HttpError as err:
        return _resp(err.status, {"error": err.message})
    except Exception:  # noqa: BLE001
        log.exception("unhandled error on %s %s", method, path)
        return _resp(500, {"error": "Something went wrong. Please try again."})
