"""Project persistence (DynamoDB, one item per project) and the public Project shape."""
from __future__ import annotations

import json

from boto3.dynamodb.conditions import Key

from botocore.exceptions import ClientError

from . import common as c

MESSAGES_KEPT = 40
MESSAGES_BYTES = 90_000  # a DynamoDB item holds 400 KB, and the edit needs most of it


class Replaced(RuntimeError):
    """The work this belongs to was cancelled, or newer work took its place."""


def _key(user_id: str, project_id: str) -> dict:
    return {"pk": f"USER#{user_id}", "sk": f"PROJECT#{project_id}"}


def media_prefix(user_id: str, project_id: str) -> str:
    return f"users/{user_id}/projects/{project_id}"


def create(user_id: str, title: str) -> dict:
    pid = c.new_id()
    ts = c.now_iso()
    item = {
        **_key(user_id, pid),
        "id": pid, "userId": user_id, "title": title[:120] or "Untitled video",
        "status": "draft", "stage": None, "error": None,
        "createdAt": ts, "updatedAt": ts,
        "clips": [], "edl": None, "render": None, "voiceover": None,
        "progress": None, "ops": [], "messages": [], "warnings": [],
    }
    c.table().put_item(Item=c.to_ddb(item))
    return item


def get(user_id: str, project_id: str) -> dict | None:
    # Strongly consistent: the queue and the pipeline act on what was saved a moment before.
    res = c.table().get_item(Key=_key(user_id, project_id), ConsistentRead=True)
    return c.from_ddb(res["Item"]) if "Item" in res else None


def list_for(user_id: str) -> list[dict]:
    items, kwargs = [], {
        "KeyConditionExpression": Key("pk").eq(f"USER#{user_id}") & Key("sk").begins_with("PROJECT#")
    }
    while True:
        res = c.table().query(**kwargs)
        items += [c.from_ddb(i) for i in res["Items"]]
        if "LastEvaluatedKey" not in res:
            break
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]
    return sorted(items, key=lambda p: p["createdAt"], reverse=True)


def update(user_id: str, project_id: str, **fields) -> dict:
    return _update(user_id, project_id, fields)


def _update(user_id: str, project_id: str, fields: dict, condition: str = "attribute_exists(pk)",
            names: dict | None = None, values: dict | None = None) -> dict:
    fields = {**fields, "updatedAt": c.now_iso()}
    res = c.table().update_item(
        Key=_key(user_id, project_id),
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
        ExpressionAttributeNames={f"#{k}": k for k in fields} | (names or {}),
        ExpressionAttributeValues={f":{k}": v for k, v in c.to_ddb(fields).items()} | (values or {}),
        ConditionExpression=condition,
        ReturnValues="ALL_NEW",
    )
    return c.from_ddb(res["Attributes"])


# ---- one piece of work ("run") on a project -------------------------------------------------------
# Making or changing a video takes minutes, across the pipeline and the person's computer. Each piece of
# work has a run id, saved on the project. Whoever works on it writes only while that id is still there,
# so work that was cancelled or replaced can never overwrite what came after it.

KEPT = ("edl", "ops", "planModel", "planSource", "userEdited", "suggestedCaption")


def _undo_key(user_id: str, project_id: str) -> dict:
    return {"pk": f"USER#{user_id}", "sk": f"UNDO#{project_id}"}


def keep_for_undo(user_id: str, p: dict, run: str) -> None:
    """Remembers the edit as it is now, to go back to when this run fails or is cancelled."""
    c.table().put_item(Item={**_undo_key(user_id, p["id"]), "runId": run,
                             "data": json.dumps({k: p.get(k) for k in KEPT})})


def begin(user_id: str, p: dict, mode: str, stage: str, **fields) -> dict:
    """Marks the project as being worked on, with a new run id."""
    run = c.new_id()
    if mode in ("generate", "prompt"):  # work on the person's own hand edits keeps them, whatever happens
        keep_for_undo(user_id, p, run)
    return update(user_id, p["id"], status="processing", stage=stage, progress=None, error=None,
                  runId=run, runMode=mode, jobId=None, **fields)


def update_run(user_id: str, project_id: str, run: str | None, **fields) -> dict:
    """Like update, but only while this run is the one at work. Raises Replaced otherwise."""
    same = "#run_ = :run_" if run else "(attribute_not_exists(#run_) OR #run_ = :run_)"
    try:
        return _update(user_id, project_id, fields, f"attribute_exists(pk) AND {same} AND #status_ = :processing_",
                       {"#run_": "runId", "#status_": "status"}, {":run_": run, ":processing_": "processing"})
    except ClientError as err:
        if err.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            raise Replaced("This work was cancelled.") from err
        raise


def end_run(user_id: str, project_id: str, run: str | None, error: str | None = None,
            cancelled: bool = False) -> dict:
    """Stops a run that failed or was cancelled. The last good video stays, with the edit that made it."""
    p = get(user_id, project_id)
    if not p or p.get("runId") != run or p.get("status") != "processing":
        raise Replaced("This work was cancelled.")
    fields = {"status": "ready" if p.get("render") else ("draft" if cancelled else "failed"),
              "stage": None, "progress": None, "error": error, "runId": None, "jobId": None}
    # A first video whose build failed keeps its new edit, so "Make the video" can try it again.
    if p.get("render") or cancelled or p.get("runMode") != "generate":
        undo = c.table().get_item(Key=_undo_key(user_id, project_id), ConsistentRead=True).get("Item")
        if undo and undo.get("runId") == run:
            fields |= json.loads(undo["data"])
    return update_run(user_id, project_id, run, **fields)


def message(role: str, text: str, model: str | None = None) -> dict:
    return {"id": c.new_id(), "role": role, "text": text.strip()[:2000], "at": c.now_iso(), "model": model}


def with_message(p: dict, msg: dict) -> list[dict]:
    """The conversation with one more message: the newest 40, and never so much that the item gets too big."""
    out = [*(p.get("messages") or []), msg][-MESSAGES_KEPT:]
    while len(out) > 1 and sum(len(m["text"].encode()) for m in out) > MESSAGES_BYTES:
        out.pop(0)
    return out


def delete(user_id: str, project_id: str) -> None:
    from . import resolve_link
    resolve_link.delete_jobs(user_id, project_id)
    c.table().delete_item(Key=_key(user_id, project_id))
    c.table().delete_item(Key=_undo_key(user_id, project_id))
    prefix = media_prefix(user_id, project_id) + "/"
    paginator = c.s3().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=c.MEDIA_BUCKET, Prefix=prefix):
        objs = [{"Key": o["Key"]} for o in page.get("Contents", [])]
        if objs:
            c.s3().delete_objects(Bucket=c.MEDIA_BUCKET, Delete={"Objects": objs})


def public(p: dict) -> dict:
    """The Project shape from docs/API.md, with signed media URLs."""
    clips = sorted(p.get("clips") or [], key=lambda x: x["order"])
    out_clips = [
        {
            "id": cl["id"], "filename": cl["filename"], "order": cl["order"],
            "status": cl["status"], "duration": cl.get("duration"),
            "url": c.presign_get(cl["key"]) if cl["status"] == "uploaded" else None,
        }
        for cl in clips
    ]
    render = None
    if p.get("render"):
        r = p["render"]
        safe = "".join(ch for ch in p["title"] if ch.isalnum() or ch in " -_").strip() or "video"
        render = {
            "url": c.presign_get(r["key"]),
            "downloadUrl": c.presign_get(r["key"], download_name=f"{safe}.mp4"),
            "posterUrl": c.presign_get(r["posterKey"]) if r.get("posterKey") else "",
            "duration": r["duration"], "renderedAt": r["renderedAt"],
        }
    voiceover = {"url": c.presign_get(p["voiceover"]["key"])} if p.get("voiceover") else None
    ref = p.get("reference")
    reference = None
    if ref:
        a = ref.get("analysis") or {}
        reference = {"filename": ref.get("filename") or "Example video", "url": c.presign_get(ref["key"]),
                     "duration": ref.get("duration") or a.get("duration"),
                     "averageShot": a.get("averageShot")}
    return {
        "id": p["id"], "title": p["title"], "status": p["status"], "stage": p.get("stage"),
        "error": p.get("error"), "createdAt": p["createdAt"], "updatedAt": p["updatedAt"],
        "clips": out_clips, "edl": p.get("edl"), "render": render, "voiceover": voiceover,
        "progress": p.get("progress"), "ops": p.get("ops") or [], "warnings": p.get("warnings") or [],
        "messages": [{k: m.get(k) for k in ("id", "role", "text", "at", "model")} for m in p.get("messages") or []],
        "brief": p.get("brief") or "", "reference": reference,
        "suggestedCaption": p.get("caption") or p.get("suggestedCaption"),
        "planModel": p.get("planModel"), "userEdited": bool(p.get("userEdited")),
        "publications": [{k: x.get(k) for k in ("platform", "status", "url", "error", "publishedAt", "stats")}
                         for x in (p.get("publications") or [])],
    }
