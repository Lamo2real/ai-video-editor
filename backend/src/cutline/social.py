"""Connected accounts, publishing jobs, stats collection and the weekly learning loop."""
from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import tempfile
import time
from datetime import date, datetime, timedelta, timezone

import boto3
from boto3.dynamodb.conditions import Attr, Key

from . import common as c
from . import ai, learning, monetization, platforms, store

log = logging.getLogger()

NOTES = {
    "tiktok": "TikTok sends videos to your TikTok inbox. Open TikTok and tap post to finish.",
    "instagram": "Needs an Instagram professional account linked to a Facebook Page.",
    "facebook": "Posts Reels to your Facebook Page.",
    "youtube": "Posts as YouTube Shorts.",
}


# ---- connections ---------------------------------------------------------------------------------

def _conn_key(uid: str, provider: str) -> dict:
    return {"pk": f"USER#{uid}", "sk": f"CONN#{provider}"}


def get_conn(uid: str, provider: str) -> dict | None:
    item = c.table().get_item(Key=_conn_key(uid, provider)).get("Item")
    return c.from_ddb(item["data"]) | {"connectedAt": item["connectedAt"]} if item else None


def save_conn(uid: str, provider: str, data: dict, connected_at: str | None = None) -> None:
    data = {k: v for k, v in data.items() if k != "connectedAt"}
    c.table().put_item(Item=c.to_ddb({**_conn_key(uid, provider), "data": data,
                                      "connectedAt": connected_at or c.now_iso()}))


def delete_conn(uid: str, provider: str) -> None:
    c.table().delete_item(Key=_conn_key(uid, provider))


def list_connections(uid: str) -> list[dict]:
    out = []
    for p in platforms.PLATFORMS:
        prov = platforms.PROVIDER[p]
        conn = get_conn(uid, prov)
        if not platforms.app_credentials(prov) and not conn:
            status = "needs_setup"
        else:
            status = "connected" if conn and (p != "instagram" or conn.get("igUserId")) else "not_connected"
        name = None
        if conn:
            name = ("@" + conn["igUsername"]) if p == "instagram" and conn.get("igUsername") else conn.get("accountName")
        out.append({"platform": p, "status": status, "accountName": name if status == "connected" else None,
                    "connectedAt": conn.get("connectedAt") if status == "connected" else None, "note": NOTES[p]})
    return out


def start_login(uid: str, platform: str, redirect_uri: str) -> str:
    prov = platforms.PROVIDER[platform]
    if not platforms.app_credentials(prov):
        raise ValueError("This platform is not set up yet. The app owner needs to add its API keys.")
    state = secrets.token_urlsafe(24)
    verifier, challenge = platforms.pkce()
    c.table().put_item(Item={"pk": f"STATE#{state}", "sk": "STATE", "uid": uid, "provider": prov,
                             "platform": platform, "verifier": verifier, "ttl": int(time.time()) + 900})
    return platforms.authorize_url(prov, state, redirect_uri, challenge)


def finish_login(state: str, code: str, redirect_uri_for) -> str:
    """Returns the platform name. Raises ValueError with a friendly message on failure."""
    key = {"pk": f"STATE#{state}", "sk": "STATE"}
    item = c.table().get_item(Key=key).get("Item")
    if not item or int(item["ttl"]) < time.time():
        raise ValueError("The login link expired. Please try again.")
    c.table().delete_item(Key=key)
    try:
        data = platforms.exchange(item["provider"], code, redirect_uri_for(item["platform"]), item["verifier"])
    except platforms.PublishError as e:
        raise ValueError(str(e)) from None
    save_conn(item["uid"], item["provider"], data)
    return item["platform"]


def usable_conn(uid: str, platform: str) -> dict:
    prov = platforms.PROVIDER[platform]
    conn = get_conn(uid, prov)
    if not conn:
        raise platforms.PublishError(f"Connect {platform.title()} in Settings first.")
    conn, changed = platforms.fresh(prov, conn)
    if changed:
        save_conn(uid, prov, conn, conn.get("connectedAt"))
    return conn


# ---- publishing ----------------------------------------------------------------------------------

def _set_publication(uid: str, pid: str, platform: str, **fields) -> None:
    p = store.get(uid, pid)
    pubs = p.get("publications") or []
    for pub in pubs:
        if pub["platform"] == platform:
            pub.update(fields)
    store.update(uid, pid, publications=pubs)


def publish_task(event: dict) -> dict:
    """Worker task: post one project's render to one platform."""
    uid, pid, platform = event["userId"], event["projectId"], event["platform"]
    _set_publication(uid, pid, platform, status="publishing")
    p = store.get(uid, pid)
    wd = tempfile.mkdtemp(dir="/tmp" if os.path.isdir("/tmp") else None)
    try:
        conn = usable_conn(uid, platform)
        path = os.path.join(wd, "video.mp4")
        c.s3().download_file(c.MEDIA_BUCKET, p["render"]["key"], path)
        url = c.presign_get(p["render"]["key"], expires=3 * 3600)
        res = platforms.publish(platform, conn, path, url, event.get("caption") or "")
        _set_publication(uid, pid, platform, status=res["status"], url=res["url"], postId=res["postId"],
                         publishedAt=c.now_iso(), error=None)
    except Exception as e:  # noqa: BLE001
        log.exception("publish failed")
        msg = str(e) if isinstance(e, platforms.PublishError) else "Posting failed. Check the connection in Settings and try again."
        _set_publication(uid, pid, platform, status="failed", error=msg[:300])
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    return event


def queue_publish(uid: str, p: dict, wanted: list[str], caption: str) -> dict:
    pubs = {x["platform"]: x for x in (p.get("publications") or [])}
    for platform in wanted:
        pubs[platform] = {"platform": platform, "status": "queued", "url": None, "error": None,
                          "publishedAt": None, "postId": None, "stats": None}
    p = store.update(uid, p["id"], publications=list(pubs.values()), caption=caption)
    lam = boto3.client("lambda", region_name=c.REGION)
    for platform in wanted:
        lam.invoke(FunctionName=os.environ["WORKER_FUNCTION"], InvocationType="Event",
                   Payload=json.dumps({"task": "publish", "userId": uid, "projectId": p["id"],
                                       "platform": platform, "caption": caption}).encode())
    return p


# ---- stats ---------------------------------------------------------------------------------------

ZERO = {"views": 0, "likes": 0, "comments": 0, "shares": 0}


def _add(a: dict, b: dict | None) -> dict:
    return {k: a[k] + int((b or {}).get(k, 0) or 0) for k in ZERO}


def _users_with_connections() -> set[str]:
    uids, kwargs = set(), {"FilterExpression": Attr("sk").begins_with("CONN#"), "ProjectionExpression": "pk"}
    while True:
        res = c.table().scan(**kwargs)
        uids |= {i["pk"].split("#", 1)[1] for i in res["Items"]}
        if "LastEvaluatedKey" not in res:
            return uids
        kwargs["ExclusiveStartKey"] = res["LastEvaluatedKey"]


def collect_user(uid: str) -> None:
    accounts, tiktok_videos = {}, []
    for platform in platforms.PLATFORMS:
        try:
            conn = usable_conn(uid, platform)
            accounts[platform] = platforms.account_metrics(platform, conn)
            tiktok_videos = accounts[platform].pop("videos", tiktok_videos) if platform == "tiktok" else tiktok_videos
        except Exception:  # noqa: BLE001 - one broken platform must not stop the others
            log.info("skip %s for %s", platform, uid, exc_info=True)

    prev = c.from_ddb(c.table().get_item(Key={"pk": f"USER#{uid}", "sk": "ACCOUNTS"}).get("Item", {}))
    for platform, acct in accounts.items():
        old = (prev.get("accounts") or {}).get(platform) or {}
        if old.get("followers") is not None and acct.get("followers") is not None and prev.get("at"):
            days = max(0.25, (time.time() - prev["at"]) / 86400)
            rate = (acct["followers"] - old["followers"]) / days
            acct["followersPerDay"] = round(0.7 * (old.get("followersPerDay") or rate) + 0.3 * rate, 3)

    day_total = dict(ZERO)
    used_tiktok = set()
    for p in store.list_for(uid):
        pubs, changed = p.get("publications") or [], False
        for pub in pubs:
            if pub.get("status") not in ("published", "sent_to_drafts"):
                continue
            counts = None
            try:
                if pub["platform"] == "tiktok":
                    sent = datetime.fromisoformat(pub["publishedAt"].replace("Z", "+00:00")).timestamp()
                    match = next((v for v in sorted(tiktok_videos, key=lambda v: v["createTime"])
                                  if v["createTime"] >= sent - 60 and v["id"] not in used_tiktok), None)
                    if match:
                        used_tiktok.add(match["id"])
                        counts, pub["url"], pub["status"] = match["counts"], match["url"], "published"
                elif pub["platform"] in accounts:
                    counts = platforms.post_counts(pub["platform"], usable_conn(uid, pub["platform"]), pub["postId"])
            except Exception:  # noqa: BLE001
                log.info("stats failed for %s %s", p["id"], pub["platform"], exc_info=True)
            if counts:
                pub["stats"], changed = counts, True
            day_total = _add(day_total, pub.get("stats"))
        if changed:
            store.update(uid, p["id"], publications=pubs)

    c.table().put_item(Item=c.to_ddb({"pk": f"USER#{uid}", "sk": "ACCOUNTS", "accounts": accounts,
                                      "at": int(time.time()), "updatedAt": c.now_iso()}))
    # Cumulative totals per day; daily views are the difference between days.
    c.table().put_item(Item=c.to_ddb({"pk": f"USER#{uid}", "sk": f"DAY#{date.today().isoformat()}",
                                      "totals": day_total}))


def collect_all(_event=None) -> dict:
    users = _users_with_connections()
    for uid in users:
        collect_user(uid)
    return {"users": len(users)}


def stats_for(uid: str) -> dict:
    acct_item = c.from_ddb(c.table().get_item(Key={"pk": f"USER#{uid}", "sk": "ACCOUNTS"}).get("Item", {}))
    accounts = acct_item.get("accounts") or {}
    now = datetime.now(timezone.utc)
    periods = {"thisMonth": dict(ZERO), "thisYear": dict(ZERO), "allTime": dict(ZERO)}
    per_platform = {p: dict(ZERO) for p in platforms.PLATFORMS}
    videos = []
    for p in store.list_for(uid):
        pubs = [x for x in (p.get("publications") or []) if x.get("publishedAt")]
        if not pubs:
            continue
        published = min(x["publishedAt"] for x in pubs)
        when = datetime.fromisoformat(published.replace("Z", "+00:00"))
        totals = dict(ZERO)
        for x in pubs:
            totals = _add(totals, x.get("stats"))
            per_platform[x["platform"]] = _add(per_platform[x["platform"]], x.get("stats"))
        periods["allTime"] = _add(periods["allTime"], totals)
        if when.year == now.year:
            periods["thisYear"] = _add(periods["thisYear"], totals)
            if when.month == now.month:
                periods["thisMonth"] = _add(periods["thisMonth"], totals)
        eng = (totals["likes"] + totals["comments"] + totals["shares"]) / totals["views"] if totals["views"] else 0
        public = store.public(p)
        videos.append({"projectId": p["id"], "title": p["title"],
                       "posterUrl": (public.get("render") or {}).get("posterUrl", ""), "publishedAt": published,
                       "totals": totals, "engagementRate": round(eng, 4),
                       "platforms": [{"platform": x["platform"], "url": x.get("url"),
                                      "counts": x.get("stats") or dict(ZERO)} for x in pubs]})
    videos.sort(key=lambda v: (v["totals"]["views"], v["engagementRate"]), reverse=True)

    start = (now.date() - timedelta(days=90)).isoformat()
    res = c.table().query(KeyConditionExpression=Key("pk").eq(f"USER#{uid}") & Key("sk").between(
        f"DAY#{start}", "DAY#9999"))
    days = [(i["sk"][4:], c.from_ddb(i["totals"])["views"]) for i in res["Items"]]
    daily, prev = [], None
    for d, total in days:
        daily.append({"date": d, "views": max(0, total - prev) if prev is not None else 0})
        prev = total
    connected = {x["platform"] for x in list_connections(uid) if x["status"] == "connected"}
    return {
        "updatedAt": acct_item.get("updatedAt"),
        "periods": periods,
        "platforms": [{"platform": p, "connected": p in connected,
                       "followers": (accounts.get(p) or {}).get("followers"), "allTime": per_platform[p]}
                      for p in platforms.PLATFORMS],
        "daily": daily,
        "videos": videos,
        "monetization": monetization.evaluate({p: v for p, v in accounts.items() if p in connected}),
    }


# ---- learning ------------------------------------------------------------------------------------

LEARN_PROMPT = """You coach a short-form video creator. Below are their recently published videos, best first,
with the measurable edit choices of each (shot count and on-screen length, zoom and sound share, how shots
are joined, timelapses, the opening words) and how each performed. "score" is views adjusted for the video's
age and boosted by likes, comments and shares. "userEdited" means the creator changed the AI's edit by hand
before posting: weigh those choices strongly, they show the creator's taste.
Find what the best performers do differently from the rest. Write at most 8 short, concrete rules the AI
editor should follow for this creator's next videos, with numbers where you can (for example shot length or
how many zooms). Plain text, one rule per line, no preamble. If there is too little data, give the 3 safest
rules.
The screen layout is fixed and not yours to change: eyes on the upper third, captions in the middle band,
objects above the head or under the captions, nothing under the app's buttons or description. Never write
a rule that moves captions, faces or objects elsewhere."""


def _learn_rows(uid: str) -> list[dict]:
    rows = []
    for p in store.list_for(uid):
        pubs = [x for x in (p.get("publications") or []) if x.get("stats") and x.get("publishedAt")]
        if not pubs or not (p.get("edl") or {}).get("segments"):
            continue
        t = dict(ZERO)
        for x in pubs:
            t = _add(t, x["stats"])
        rows.append({"project": p, "totals": t, "publishedAt": min(x["publishedAt"] for x in pubs)})
    return rows


def learn_user(uid: str) -> None:
    ranked = learning.rank(_learn_rows(uid))
    if not ranked:
        return
    top = ranked[:learning.top_count(len(ranked))]
    profile = learning.style_profile([r["project"]["edl"] for r in top])
    best = top[0]["project"]
    summary = [{
        "title": r["project"]["title"], "score": r["score"], "ageDays": r["ageDays"], "results": r["totals"],
        "userEdited": bool(r["project"].get("userEdited")), "caption": (r["project"].get("caption") or "")[:300],
        **learning.edit_facts(r["project"]["edl"]),
    } for r in ranked[:40]]

    rules = ""
    try:
        text, _used = ai.complete(ai.user_model(uid), LEARN_PROMPT, [("text", json.dumps(summary))],
                                  max_tokens=4000, effort="medium")
        rules = text.strip()[:3000]
    except Exception:  # noqa: BLE001 - the measured profile below is still worth keeping
        log.exception("writing rules failed for %s", uid)
    c.table().put_item(Item={
        "pk": f"USER#{uid}", "sk": "INSIGHTS", "text": rules, "updatedAt": c.now_iso(),
        "profile": json.dumps(profile), "profileText": learning.profile_text(profile),
        "example": learning.example_edit(best["edl"]), "exampleTitle": best["title"],
        "basedOn": [r["project"]["title"] for r in top],
    })


def planner_brief(uid: str) -> str:
    item = c.table().get_item(Key={"pk": f"USER#{uid}", "sk": "INSIGHTS"}).get("Item")
    if not item:
        return ""
    return learning.brief(item.get("text", ""), json.loads(item.get("profile") or "{}"),
                          list(item.get("example") or []), item.get("exampleTitle", ""))


def learn_all(_event=None) -> dict:
    users = _users_with_connections()
    for uid in users:
        try:
            learn_user(uid)
        except Exception:  # noqa: BLE001
            log.exception("learning failed for %s", uid)
    return {"users": len(users)}


def insights(uid: str) -> dict:
    item = c.table().get_item(Key={"pk": f"USER#{uid}", "sk": "INSIGHTS"}).get("Item")
    item = item or {}
    return {"text": item.get("text", ""), "updatedAt": item.get("updatedAt"),
            "profileText": item.get("profileText", ""), "basedOn": list(item.get("basedOn") or [])}
