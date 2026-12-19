"""Project persistence (DynamoDB, one item per project) and the public Project shape."""
from __future__ import annotations

from boto3.dynamodb.conditions import Key

from . import common as c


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
    }
    c.table().put_item(Item=c.to_ddb(item))
    return item


def get(user_id: str, project_id: str) -> dict | None:
    res = c.table().get_item(Key=_key(user_id, project_id))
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
    fields["updatedAt"] = c.now_iso()
    names = {f"#{k}": k for k in fields}
    values = {f":{k}": v for k, v in c.to_ddb(fields).items()}
    res = c.table().update_item(
        Key=_key(user_id, project_id),
        UpdateExpression="SET " + ", ".join(f"#{k} = :{k}" for k in fields),
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
        ConditionExpression="attribute_exists(pk)",
        ReturnValues="ALL_NEW",
    )
    return c.from_ddb(res["Attributes"])


def delete(user_id: str, project_id: str) -> None:
    c.table().delete_item(Key=_key(user_id, project_id))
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
        "brief": p.get("brief") or "", "reference": reference,
        "suggestedCaption": p.get("caption") or p.get("suggestedCaption"),
        "planModel": p.get("planModel"), "userEdited": bool(p.get("userEdited")),
        "publications": [{k: x.get(k) for k in ("platform", "status", "url", "error", "publishedAt", "stats")}
                         for x in (p.get("publications") or [])],
    }
