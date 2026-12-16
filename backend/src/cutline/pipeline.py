"""Step Functions task handler (one Lambda, dispatched on event["task"]).

generate: prepare -> (wait, check)* -> plan -> render
render / voiceover: render
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile

from . import common as c
from . import ai, ffmpeg, planner, render, social, store
from .edl import normalize

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_FRAMES_PER_CLIP = 6
MAX_FRAMES_TOTAL = 48


def _workdir() -> str:
    return tempfile.mkdtemp(dir="/tmp" if os.path.isdir("/tmp") else None)


def _download(key: str, dest: str) -> str:
    c.s3().download_file(c.MEDIA_BUCKET, key, dest)
    return dest


def _uploaded_clips(p: dict) -> list[dict]:
    return sorted([cl for cl in p["clips"] if cl["status"] == "uploaded"], key=lambda x: x["order"])


def prepare(event: dict) -> dict:
    uid, pid = event["userId"], event["projectId"]
    p = store.get(uid, pid)
    prefix = store.media_prefix(uid, pid)
    clips = _uploaded_clips(p)
    if not clips:
        raise ValueError("Add at least one clip first.")
    per_clip_frames = max(1, min(MAX_FRAMES_PER_CLIP, MAX_FRAMES_TOTAL // len(clips)))
    jobs = []
    for cl in clips:
        wd = _workdir()
        try:
            src = _download(cl["key"], os.path.join(wd, "src" + os.path.splitext(cl["key"])[1]))
            info = ffmpeg.probe(src)
            cl["duration"] = round(info["duration"] or 0, 3)
            cl["hasAudio"] = info["hasAudio"]
            # Frames for the planner (small JPEGs).
            n = per_clip_frames
            for k in range(n):
                t = cl["duration"] * (k + 0.5) / n
                jpg = os.path.join(wd, f"f{k}.jpg")
                ffmpeg.run(["-ss", f"{t:.2f}", "-i", src, "-frames:v", "1", "-vf", "scale=384:-2",
                            "-q:v", "5", jpg])
                c.s3().upload_file(jpg, c.MEDIA_BUCKET, f"{prefix}/frames/{cl['id']}/{t:.2f}.jpg")
            if info["hasAudio"]:
                flac = os.path.join(wd, "audio.flac")
                ffmpeg.run(["-i", src, "-vn", "-ac", "1", "-ar", "16000", flac])
                akey = f"{prefix}/audio/{cl['id']}.flac"
                c.s3().upload_file(flac, c.MEDIA_BUCKET, akey)
                job = f"cutline-{pid}-{cl['id']}-{c.new_id()}"
                c.transcribe().start_transcription_job(
                    TranscriptionJobName=job,
                    Media={"MediaFileUri": f"s3://{c.MEDIA_BUCKET}/{akey}"},
                    MediaFormat="flac",
                    IdentifyLanguage=True,
                    OutputBucketName=c.MEDIA_BUCKET,
                    OutputKey=f"{prefix}/transcripts/{cl['id']}.json",
                )
                jobs.append(job)
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    by_id = {cl["id"]: cl for cl in clips}
    store.update(uid, pid, clips=[by_id.get(cl["id"], cl) for cl in p["clips"]], stage="transcribing")
    return {**event, "jobs": jobs, "done": not jobs}


def check(event: dict) -> dict:
    done = True
    for job in event.get("jobs", []):
        status = c.transcribe().get_transcription_job(TranscriptionJobName=job)[
            "TranscriptionJob"]["TranscriptionJobStatus"]
        if status in ("QUEUED", "IN_PROGRESS"):
            done = False
    return {**event, "done": done}


def parse_transcript(data: dict, clip_id: str) -> list[dict]:
    words = []
    for item in data.get("results", {}).get("items", []):
        text = item["alternatives"][0]["content"]
        if item["type"] == "punctuation":
            if words:
                words[-1]["text"] += text
            continue
        words.append({"text": text, "start": float(item["start_time"]),
                      "end": float(item["end_time"]), "clipId": clip_id})
    return words


def _load_words(prefix: str, clips: list[dict]) -> dict[str, list[dict]]:
    out = {}
    for cl in clips:
        try:
            body = c.s3().get_object(Bucket=c.MEDIA_BUCKET, Key=f"{prefix}/transcripts/{cl['id']}.json")["Body"]
            out[cl["id"]] = parse_transcript(json.loads(body.read()), cl["id"])
        except c.s3().exceptions.NoSuchKey:
            out[cl["id"]] = []
    return out


def _load_frames(prefix: str, clips: list[dict]) -> dict[str, list[tuple[float, bytes]]]:
    out = {}
    for cl in clips:
        res = c.s3().list_objects_v2(Bucket=c.MEDIA_BUCKET, Prefix=f"{prefix}/frames/{cl['id']}/")
        frames = []
        for o in res.get("Contents", []):
            t = float(os.path.basename(o["Key"])[:-4])
            frames.append((t, c.s3().get_object(Bucket=c.MEDIA_BUCKET, Key=o["Key"])["Body"].read()))
        out[cl["id"]] = sorted(frames)
    return out


def plan(event: dict) -> dict:
    uid, pid = event["userId"], event["projectId"]
    store.update(uid, pid, stage="planning")
    p = store.get(uid, pid)
    prefix = store.media_prefix(uid, pid)
    clips = [cl for cl in _uploaded_clips(p) if cl.get("duration")]
    words = _load_words(prefix, clips)
    c.s3().put_object(Bucket=c.MEDIA_BUCKET, Key=f"{prefix}/transcripts/words.json",
                      Body=json.dumps(words).encode(), ContentType="application/json")
    edl, source, caption, model = planner.plan(clips, words, _load_frames(prefix, clips),
                                               social.planner_brief(uid), ai.user_model(uid))
    store.update(uid, pid, edl=edl, planSource=source, suggestedCaption=caption,
                 planModel=ai.name_of(model) if model else None, userEdited=False)
    return {**event, "planSource": source}


def do_render(event: dict) -> dict:
    uid, pid = event["userId"], event["projectId"]
    store.update(uid, pid, stage="rendering")
    p = store.get(uid, pid)
    prefix = store.media_prefix(uid, pid)
    clips = {cl["id"]: cl for cl in _uploaded_clips(p)}
    edl = normalize(p["edl"], {k: v.get("duration") for k, v in clips.items()})
    wd = _workdir()
    try:
        sources = {}
        for cid in {s["clipId"] for s in edl["segments"]}:
            cl = clips[cid]
            path = _download(cl["key"], os.path.join(wd, f"clip_{cid}{os.path.splitext(cl['key'])[1]}"))
            has_audio = cl.get("hasAudio")
            if has_audio is None:
                has_audio = ffmpeg.probe(path)["hasAudio"]
            sources[cid] = {"path": path, "hasAudio": has_audio}
        vo = None
        if p.get("voiceover"):
            vo = _download(p["voiceover"]["key"], os.path.join(wd, "voiceover.bin"))
        out = os.path.join(wd, "final.mp4")
        result = render.render(edl, sources, wd, out, voiceover=vo)
        version = c.new_id()
        key, poster_key = f"{prefix}/renders/{version}.mp4", f"{prefix}/renders/{version}.jpg"
        c.s3().upload_file(out, c.MEDIA_BUCKET, key, ExtraArgs={"ContentType": "video/mp4"})
        c.s3().upload_file(result["poster"], c.MEDIA_BUCKET, poster_key, ExtraArgs={"ContentType": "image/jpeg"})
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    store.update(uid, pid, edl=edl, status="ready", stage=None, error=None,
                 render={"key": key, "posterKey": poster_key, "duration": result["duration"],
                         "renderedAt": c.now_iso()})
    return {**event, "rendered": key}


def fail(event: dict) -> dict:
    uid, pid = event["userId"], event["projectId"]
    cause = event.get("error", {}).get("Cause", "")
    try:
        msg = json.loads(cause).get("errorMessage", "")
    except (ValueError, AttributeError):
        msg = ""
    friendly = msg if msg and len(msg) < 140 and "\n" not in msg else "Something went wrong while making the video. Please try again."
    store.update(uid, pid, status="failed", stage=None, error=friendly)
    return event


def _social(name):
    def run(event):
        from . import social
        return getattr(social, name)(event)
    return run


TASKS = {"prepare": prepare, "check": check, "plan": plan, "render": do_render, "fail": fail,
         "publish": _social("publish_task"), "collect_stats": _social("collect_all"), "learn": _social("learn_all")}


def handler(event, _context):
    log.info("task %s project %s", event.get("task"), event.get("projectId"))
    return TASKS[event["task"]](event)
