"""Official platform APIs: login (OAuth), publishing, and stats.

Providers: "google" (YouTube), "meta" (Instagram + Facebook Page), "tiktok".
App credentials live in SSM Parameter Store under /cutline/oauth/{provider}/client_id|client_secret.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import time
from datetime import date, timedelta
from functools import lru_cache

import boto3

from . import http

GRAPH = "https://graph.facebook.com/v23.0"
PROVIDER = {"youtube": "google", "instagram": "meta", "facebook": "meta", "tiktok": "tiktok"}
PLATFORMS = ["youtube", "instagram", "facebook", "tiktok"]
UNSET = "unset"

SCOPES = {
    "google": "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly "
              "https://www.googleapis.com/auth/yt-analytics.readonly",
    "meta": "pages_show_list,pages_read_engagement,pages_manage_posts,read_insights,business_management,"
            "instagram_basic,instagram_content_publish,instagram_manage_insights",
    "tiktok": "user.info.basic,user.info.stats,video.upload,video.list",
}


class PublishError(RuntimeError):
    pass


# ---- credentials ---------------------------------------------------------------------------------

@lru_cache(maxsize=None)
def _ssm():
    return boto3.client("ssm")


def app_credentials(provider: str) -> tuple[str, str] | None:
    prefix = os.environ.get("OAUTH_PARAM_PREFIX", "/cutline/oauth")
    try:
        res = _ssm().get_parameters(Names=[f"{prefix}/{provider}/client_id", f"{prefix}/{provider}/client_secret"],
                                    WithDecryption=True)
    except Exception:  # noqa: BLE001
        return None
    vals = {p["Name"].rsplit("/", 1)[1]: p["Value"] for p in res.get("Parameters", [])}
    cid, secret = vals.get("client_id"), vals.get("client_secret")
    if not cid or not secret or UNSET in (cid, secret):
        return None
    return cid, secret


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# ---- login ---------------------------------------------------------------------------------------

def authorize_url(provider: str, state: str, redirect_uri: str, challenge: str) -> str:
    cid, _ = app_credentials(provider)
    if provider == "google":
        base, params = "https://accounts.google.com/o/oauth2/v2/auth", {
            "client_id": cid, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES["google"],
            "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256"}
    elif provider == "meta":
        base, params = "https://www.facebook.com/v23.0/dialog/oauth", {
            "client_id": cid, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES["meta"],
            "state": state}
    else:
        base, params = "https://www.tiktok.com/v2/auth/authorize/", {
            "client_key": cid, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPES["tiktok"],
            "state": state}
    from urllib.parse import urlencode
    return f"{base}?{urlencode(params)}"


def exchange(provider: str, code: str, redirect_uri: str, verifier: str) -> dict:
    """Trade the login code for tokens and look up the account. Returns the stored connection."""
    cid, secret = app_credentials(provider)
    now = int(time.time())
    if provider == "google":
        tok = http.post("https://oauth2.googleapis.com/token", data={
            "code": code, "client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri,
            "grant_type": "authorization_code", "code_verifier": verifier})
        conn = {"accessToken": tok["access_token"], "refreshToken": tok.get("refresh_token"),
                "expiresAt": now + int(tok.get("expires_in", 3600)) - 60}
        ch = http.get("https://www.googleapis.com/youtube/v3/channels",
                      params={"part": "snippet", "mine": "true"}, headers=_bearer(conn))["items"][0]
        return {**conn, "channelId": ch["id"], "accountName": ch["snippet"]["title"]}
    if provider == "meta":
        short = http.get(f"{GRAPH}/oauth/access_token", params={
            "client_id": cid, "client_secret": secret, "redirect_uri": redirect_uri, "code": code})
        long = http.get(f"{GRAPH}/oauth/access_token", params={
            "grant_type": "fb_exchange_token", "client_id": cid, "client_secret": secret,
            "fb_exchange_token": short["access_token"]})
        pages = http.get(f"{GRAPH}/me/accounts", params={
            "fields": "id,name,access_token,instagram_business_account{id,username}",
            "access_token": long["access_token"]}).get("data", [])
        if not pages:
            raise PublishError("No Facebook Page found. Create a Page and link your Instagram professional account to it.")
        page = next((p for p in pages if p.get("instagram_business_account")), pages[0])
        ig = page.get("instagram_business_account") or {}
        return {"userToken": long["access_token"], "pageId": page["id"], "pageName": page["name"],
                "pageToken": page["access_token"], "igUserId": ig.get("id"), "igUsername": ig.get("username"),
                "accountName": page["name"]}
    tok = http.post("https://open.tiktokapis.com/v2/oauth/token/", data={
        "client_key": cid, "client_secret": secret, "code": code, "grant_type": "authorization_code",
        "redirect_uri": redirect_uri})
    conn = {"accessToken": tok["access_token"], "refreshToken": tok["refresh_token"], "openId": tok["open_id"],
            "expiresAt": now + int(tok.get("expires_in", 86400)) - 60}
    info = http.get("https://open.tiktokapis.com/v2/user/info/", params={"fields": "display_name"},
                    headers=_bearer(conn))
    return {**conn, "accountName": info.get("data", {}).get("user", {}).get("display_name") or "TikTok"}


def fresh(provider: str, conn: dict) -> tuple[dict, bool]:
    """Refresh an expired access token. Returns (connection, changed)."""
    if provider == "meta" or conn.get("expiresAt", 0) > time.time() + 60:
        return conn, False
    cid, secret = app_credentials(provider)
    if provider == "google":
        tok = http.post("https://oauth2.googleapis.com/token", data={
            "client_id": cid, "client_secret": secret, "refresh_token": conn["refreshToken"],
            "grant_type": "refresh_token"})
    else:
        tok = http.post("https://open.tiktokapis.com/v2/oauth/token/", data={
            "client_key": cid, "client_secret": secret, "refresh_token": conn["refreshToken"],
            "grant_type": "refresh_token"})
    conn = {**conn, "accessToken": tok["access_token"],
            "expiresAt": int(time.time()) + int(tok.get("expires_in", 3600)) - 60}
    if tok.get("refresh_token"):
        conn["refreshToken"] = tok["refresh_token"]
    return conn, True


def _bearer(conn: dict) -> dict:
    return {"Authorization": f"Bearer {conn['accessToken']}"}


# ---- publishing ----------------------------------------------------------------------------------

def publish(platform: str, conn: dict, video_path: str, video_url: str, caption: str) -> dict:
    """Returns {status: published|sent_to_drafts, url, postId}."""
    if platform == "youtube":
        return _youtube_upload(conn, video_path, caption)
    if platform == "instagram":
        return _instagram_reel(conn, video_url, caption)
    if platform == "facebook":
        return _facebook_reel(conn, video_url, caption)
    return _tiktok_inbox(conn, video_path)


def _title(caption: str) -> str:
    first = (caption.strip().splitlines() or ["New video"])[0]
    first = " ".join(w for w in first.split() if not w.startswith("#")) or "New video"
    title = first[:90]
    return title if "#shorts" in title.lower() else f"{title} #Shorts"


def _youtube_upload(conn: dict, path: str, caption: str) -> dict:
    size = os.path.getsize(path)
    _, headers = http.request(
        "POST", "https://www.googleapis.com/upload/youtube/v3/videos",
        params={"uploadType": "resumable", "part": "snippet,status"},
        json_body={"snippet": {"title": _title(caption), "description": caption[:4900], "categoryId": "22"},
                   "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}},
        headers={**_bearer(conn), "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    location = headers.get("Location") or headers.get("location")
    with open(path, "rb") as f:
        video, _ = http.request("PUT", location, body=f.read(), timeout=600,
                                headers={**_bearer(conn), "Content-Type": "video/mp4"})
    vid = video["id"]
    return {"status": "published", "postId": vid, "url": f"https://www.youtube.com/shorts/{vid}"}


def _instagram_reel(conn: dict, url: str, caption: str) -> dict:
    if not conn.get("igUserId"):
        raise PublishError("Link an Instagram professional account to your Facebook Page, then connect again.")
    token = conn["pageToken"]
    container = http.post(f"{GRAPH}/{conn['igUserId']}/media", data={
        "media_type": "REELS", "video_url": url, "caption": caption[:2200], "share_to_feed": "true",
        "access_token": token})["id"]
    for _ in range(60):
        status = http.get(f"{GRAPH}/{container}", params={"fields": "status_code,status", "access_token": token})
        if status.get("status_code") == "FINISHED":
            break
        if status.get("status_code") in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram could not process the video: {status.get('status', '')[:200]}")
        time.sleep(10)
    else:
        raise PublishError("Instagram took too long to process the video.")
    media_id = http.post(f"{GRAPH}/{conn['igUserId']}/media_publish",
                         data={"creation_id": container, "access_token": token})["id"]
    link = http.get(f"{GRAPH}/{media_id}", params={"fields": "permalink", "access_token": token}).get("permalink")
    return {"status": "published", "postId": media_id, "url": link}


def _facebook_reel(conn: dict, url: str, caption: str) -> dict:
    token, page = conn["pageToken"], conn["pageId"]
    start = http.post(f"{GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": token})
    vid = start["video_id"]
    http.post(f"https://rupload.facebook.com/video-upload/v23.0/{vid}",
              headers={"Authorization": f"OAuth {token}", "file_url": url})
    http.post(f"{GRAPH}/{page}/video_reels", data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": caption[:2200],
        "access_token": token})
    return {"status": "published", "postId": vid, "url": f"https://www.facebook.com/reel/{vid}"}


def _tiktok_inbox(conn: dict, path: str) -> dict:
    """Upload to the creator's TikTok inbox; they finish posting in the TikTok app (official API)."""
    size = os.path.getsize(path)
    chunk = size if size <= 64 * 1024 ** 2 else 10 * 1024 ** 2
    count = max(1, size // chunk)
    init = http.post("https://open.tiktokapis.com/v2/post/publish/inbox/video/init/", headers=_bearer(conn),
                     json_body={"source_info": {"source": "FILE_UPLOAD", "video_size": size,
                                                "chunk_size": chunk, "total_chunk_count": count}})["data"]
    with open(path, "rb") as f:
        for i in range(count):
            start = i * chunk
            end = size - 1 if i == count - 1 else start + chunk - 1
            f.seek(start)
            http.request("PUT", init["upload_url"], body=f.read(end - start + 1), timeout=600,
                         headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {start}-{end}/{size}"})
    return {"status": "sent_to_drafts", "postId": init["publish_id"], "url": None}


# ---- stats ---------------------------------------------------------------------------------------

def _num(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def post_counts(platform: str, conn: dict, post_id: str) -> dict | None:
    if platform == "youtube":
        items = http.get("https://www.googleapis.com/youtube/v3/videos",
                         params={"part": "statistics", "id": post_id}, headers=_bearer(conn)).get("items", [])
        if not items:
            return None
        s = items[0]["statistics"]
        return {"views": _num(s.get("viewCount")), "likes": _num(s.get("likeCount")),
                "comments": _num(s.get("commentCount")), "shares": 0}
    if platform == "instagram":
        data = http.get(f"{GRAPH}/{post_id}/insights", params={
            "metric": "views,likes,comments,shares", "access_token": conn["pageToken"]}).get("data", [])
        vals = {d["name"]: _num((d.get("values") or [{}])[0].get("value", d.get("total_value", {}).get("value")))
                for d in data}
        return {k: vals.get(k, 0) for k in ("views", "likes", "comments", "shares")}
    if platform == "facebook":
        token = conn["pageToken"]
        base = http.get(f"{GRAPH}/{post_id}", params={
            "fields": "likes.summary(true),comments.summary(true)", "access_token": token})
        plays = http.get(f"{GRAPH}/{post_id}/video_insights", params={
            "metric": "blue_reels_play_count", "access_token": token}).get("data", [])
        return {"views": _num(plays[0]["values"][0]["value"]) if plays else 0,
                "likes": _num(base.get("likes", {}).get("summary", {}).get("total_count")),
                "comments": _num(base.get("comments", {}).get("summary", {}).get("total_count")), "shares": 0}
    return None  # TikTok: matched from the video list in account_metrics


def account_metrics(platform: str, conn: dict) -> dict:
    """Followers plus what monetization needs. TikTok also returns its recent videos."""
    if platform == "youtube":
        ch = http.get("https://www.googleapis.com/youtube/v3/channels",
                      params={"part": "statistics", "mine": "true"}, headers=_bearer(conn))["items"][0]["statistics"]
        out = {"followers": _num(ch.get("subscriberCount")), "watchHours365": None, "shortsViews90": None}
        today = date.today()
        try:
            rep = http.get("https://youtubeanalytics.googleapis.com/v2/reports", headers=_bearer(conn), params={
                "ids": "channel==MINE", "metrics": "estimatedMinutesWatched",
                "startDate": str(today - timedelta(days=365)), "endDate": str(today)})
            out["watchHours365"] = round(_num(rep["rows"][0][0]) / 60) if rep.get("rows") else 0
            rep = http.get("https://youtubeanalytics.googleapis.com/v2/reports", headers=_bearer(conn), params={
                "ids": "channel==MINE", "metrics": "views", "filters": "creatorContentType==SHORTS",
                "startDate": str(today - timedelta(days=90)), "endDate": str(today)})
            out["shortsViews90"] = _num(rep["rows"][0][0]) if rep.get("rows") else 0
        except http.HttpError:
            pass
        return out
    if platform == "instagram":
        if not conn.get("igUserId"):
            return {"followers": None}
        ig = http.get(f"{GRAPH}/{conn['igUserId']}", params={"fields": "followers_count",
                                                            "access_token": conn["pageToken"]})
        return {"followers": _num(ig.get("followers_count"))}
    if platform == "facebook":
        pg = http.get(f"{GRAPH}/{conn['pageId']}", params={"fields": "followers_count",
                                                          "access_token": conn["pageToken"]})
        return {"followers": _num(pg.get("followers_count"))}
    info = http.get("https://open.tiktokapis.com/v2/user/info/", headers=_bearer(conn),
                    params={"fields": "follower_count,likes_count,video_count"}).get("data", {}).get("user", {})
    vids = http.post("https://open.tiktokapis.com/v2/video/list/", headers=_bearer(conn), params={
        "fields": "id,create_time,view_count,like_count,comment_count,share_count,share_url"},
        json_body={"max_count": 20}).get("data", {}).get("videos", [])
    cutoff = time.time() - 30 * 86400
    return {"followers": _num(info.get("follower_count")),
            "views30": sum(_num(v.get("view_count")) for v in vids if v.get("create_time", 0) >= cutoff),
            "videos": [{"id": v["id"], "createTime": v.get("create_time", 0), "url": v.get("share_url"),
                        "counts": {"views": _num(v.get("view_count")), "likes": _num(v.get("like_count")),
                                   "comments": _num(v.get("comment_count")), "shares": _num(v.get("share_count"))}}
                       for v in vids]}
