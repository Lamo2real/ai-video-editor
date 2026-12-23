"""Step Functions task handler (one Lambda, dispatched on event["task"]).

generate:           prepare -> (wait, check)* -> plan -> dispatch
prompt:             revise -> dispatch (or nothing, when the edit does not change)
render / voiceover: dispatch
finish:             finish -> dispatch, at most once, when the AI corrects its own edit

dispatch only queues a job: DaVinci Resolve on the person's computer builds and renders the video
(resolve_link.py), and its report starts "finish". Every write names the run it belongs to, so work that
was cancelled or replaced stops at its next step instead of overwriting newer work.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor

from . import common as c
from . import ai, editor, ffmpeg, ops, planner, resolve_link, social, store
from .edl import normalize, speed_of, total_duration

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_FRAMES_PER_CLIP = 6
MAX_FRAMES_TOTAL = 48
SHEET_TILES = 16          # one timeline image per clip, to find the moments that matter
REFERENCE_SECONDS = 90.0  # the part of an example video that is studied
VIDEO_TILES = 20          # the timeline image of a finished video
VIDEO_TILE_WIDTH = 240
DUCK = 10 ** (-12 / 20)   # the clips' own sound under a voiceover: 12 dB quieter
CHECK_SECONDS = 420       # the AI's look at a finished video may take this long; then the video is accepted
MAX_WARNINGS = 20
SPOKEN = ("ValueError", "EdlError", "EditorError")  # errors whose text is written for the person


def _workdir() -> str:
    return tempfile.mkdtemp(dir="/tmp" if os.path.isdir("/tmp") else None)


def _save(event: dict, **fields) -> dict:
    """Writes to the project, unless this work was cancelled or replaced (then the task stops here)."""
    return store.update_run(event["userId"], event["projectId"], event.get("runId"), **fields)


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
            cl["width"], cl["height"] = info.get("width"), info.get("height")
            wide = bool(cl["width"] and cl["height"] and cl["width"] > cl["height"])
            # Frames for the planner (small JPEGs; wider for landscape footage, where people and a ball are small).
            n = per_clip_frames
            for k in range(n):
                t = cl["duration"] * (k + 0.5) / n
                jpg = os.path.join(wd, f"f{k}.jpg")
                ffmpeg.run(["-ss", f"{t:.2f}", "-i", src, "-frames:v", "1", "-vf",
                            f"scale={640 if wide else 384}:-2", "-q:v", "5", jpg])
                c.s3().upload_file(jpg, c.MEDIA_BUCKET, f"{prefix}/frames/{cl['id']}/{t:.2f}.jpg")
            # A timeline of the whole clip in one image, so the planner can find the action.
            if cl["duration"] > 1.0:
                tiles = max(4, min(SHEET_TILES, round(cl["duration"])))
                sheet = os.path.join(wd, "sheet.jpg")
                try:
                    every = ffmpeg.contact_sheet(src, cl["duration"], tiles, sheet, wide)
                    skey = f"{prefix}/sheets/{cl['id']}.jpg"
                    c.s3().upload_file(sheet, c.MEDIA_BUCKET, skey)
                    cl["sheet"] = {"key": skey, "tiles": tiles, "every": every}
                except ffmpeg.FfmpegError:
                    log.warning("no timeline sheet for clip %s", cl["id"])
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
    fields = {"clips": [by_id.get(cl["id"], cl) for cl in p["clips"]], "stage": "transcribing"}
    if p.get("reference"):
        fields["reference"] = study_reference(p["reference"], prefix)
    _save(event, **fields)
    return {**event, "jobs": jobs, "done": not jobs}


def study_reference(ref: dict, prefix: str) -> dict:
    """Measure an example video once: its length, where it cuts, and a timeline image of how it looks."""
    if (ref.get("analysis") or {}).get("key") == ref["key"]:
        return ref
    wd = _workdir()
    try:
        src = _download(ref["key"], os.path.join(wd, "ref" + os.path.splitext(ref["key"])[1]))
        info = ffmpeg.probe(src)
        dur = float(info["duration"] or 0)
        span = min(dur, REFERENCE_SECONDS)
        cuts = [t for t in ffmpeg.scene_cuts(src, span) if 0.15 < t < span - 0.15]
        edges = [0.0, *cuts, span]
        shots = [round(b - a, 2) for a, b in zip(edges, edges[1:]) if b - a > 0.05]
        wide = bool(info.get("width") and info.get("height") and info["width"] > info["height"])
        a = {"key": ref["key"], "duration": round(dur, 2), "studied": round(span, 2),
             "width": info.get("width"), "height": info.get("height"), "hasAudio": info["hasAudio"],
             "shots": len(shots), "cuts": cuts[:60],
             "averageShot": round(sum(shots) / len(shots), 2) if shots else None,
             "shortestShot": min(shots) if shots else None, "longestShot": max(shots) if shots else None}
        if span > 1.0:
            sheet = os.path.join(wd, "sheet.jpg")
            a["every"] = ffmpeg.contact_sheet(src, span, SHEET_TILES, sheet, wide)
            a["tiles"] = SHEET_TILES
            a["sheetKey"] = f"{prefix}/reference/sheet.jpg"
            c.s3().upload_file(sheet, c.MEDIA_BUCKET, a["sheetKey"])
        return {**ref, "analysis": a}
    except Exception:  # noqa: BLE001 - an example that can't be read never stops the video
        log.exception("could not study the example video")
        return ref
    finally:
        shutil.rmtree(wd, ignore_errors=True)


def _load_sheets(clips: list[dict], ref: dict | None) -> dict[str, bytes]:
    out = {}
    keys = {cl["id"]: cl["sheet"]["key"] for cl in clips if cl.get("sheet")}
    if ref and (ref.get("analysis") or {}).get("sheetKey"):
        keys["reference"] = ref["analysis"]["sheetKey"]
    for k, key in keys.items():
        try:
            out[k] = c.s3().get_object(Bucket=c.MEDIA_BUCKET, Key=key)["Body"].read()
        except Exception:  # noqa: BLE001
            log.warning("timeline sheet %s is missing", key)
    return out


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
    p = _save(event, stage="planning")
    prefix = store.media_prefix(uid, pid)
    clips = [cl for cl in _uploaded_clips(p) if cl.get("duration")]
    words = _load_words(prefix, clips)
    c.s3().put_object(Bucket=c.MEDIA_BUCKET, Key=f"{prefix}/transcripts/words.json",
                      Body=json.dumps(words).encode(), ContentType="application/json")
    ref = p.get("reference")
    edl, source, caption, model = planner.plan(
        clips, words, _load_frames(prefix, clips), social.planner_brief(uid), ai.user_model(uid),
        brief=p.get("brief") or "", reference=(ref or {}).get("analysis"), sheets=_load_sheets(clips, ref))
    # New shots, so the DaVinci steps of the old edit do not apply any more.
    _save(event, edl=edl, ops=[], planSource=source, suggestedCaption=caption,
          planModel=ai.name_of(model) if model else None, userEdited=False)
    return {**event, "planSource": source}


# ---- changing an edit in plain words -------------------------------------------------------------

def _transcripts(prefix: str, clips: list[dict]) -> dict[str, list[dict]]:
    """The words of every clip, as saved by plan (projects from before that: read again)."""
    try:
        body = c.s3().get_object(Bucket=c.MEDIA_BUCKET, Key=f"{prefix}/transcripts/words.json")["Body"]
        return json.loads(body.read())
    except Exception:  # noqa: BLE001
        try:
            return _load_words(prefix, clips)
        except Exception:  # noqa: BLE001 - without speech the edit can still be changed
            log.warning("no transcript for %s", prefix)
            return {}


def _video_sheet(render: dict | None) -> tuple[bytes, dict] | None:
    """The timeline image of the latest video. Videos from before these were saved get one now."""
    if not render:
        return None
    try:
        if render.get("sheet"):
            body = c.s3().get_object(Bucket=c.MEDIA_BUCKET, Key=render["sheet"]["key"])["Body"]
            return body.read(), render["sheet"]
        wd = _workdir()
        try:
            video = _download(render["key"], os.path.join(wd, "video.mp4"))
            return _make_sheet(video, float(render["duration"]), wd)
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    except Exception:  # noqa: BLE001 - the picture helps, but the edit can be changed without it
        log.warning("no timeline image of the latest video", exc_info=True)
        return None


def _make_sheet(video: str, duration: float, wd: str) -> tuple[bytes, dict]:
    out = os.path.join(wd, "video-sheet.jpg")
    tiles = max(4, min(VIDEO_TILES, round(duration * 1.5)))
    every = ffmpeg.contact_sheet(video, duration, tiles, out, False, VIDEO_TILE_WIDTH)
    with open(out, "rb") as f:
        return f.read(), {"tiles": tiles, "every": every}


def _material(p: dict, prefix: str) -> dict:
    clips = [cl for cl in _uploaded_clips(p) if cl.get("duration")]
    return {"clips": clips, "words": _transcripts(prefix, clips), "edl": p["edl"], "ops": ops.clean(p.get("ops")),
            "brief": p.get("brief") or "", "warnings": p.get("warnings") or [],
            "messages": p.get("messages") or [], "clip_sheets": _load_sheets(clips, None)}


def revise(event: dict) -> dict:
    """The person asked for a change: the AI answers and changes the edit."""
    uid, pid = event["userId"], event["projectId"]
    p = _save(event, stage="planning")
    messages = p.get("messages") or []
    if not messages or messages[-1]["role"] != "user":  # a retried task whose first try got through
        return {**event, "changed": True}
    m = _material(p, store.media_prefix(uid, pid))
    m["messages"] = messages[:-1]
    turn = editor.revise(ai.user_model(uid), messages[-1]["text"], m, _video_sheet(p.get("render")))
    said = store.with_message(p, store.message("assistant", turn.reply, ai.name_of(turn.model)))
    if not turn.changed:
        # Only an answer. Nothing to build.
        _save(event, messages=said, status="ready" if p.get("render") else "draft", stage=None, progress=None,
              error=None, runId=None)
        resolve_link.relax(uid)
        return {**event, "changed": False}
    _save(event, messages=said, edl=turn.edl, ops=turn.ops, planModel=ai.name_of(turn.model))
    return {**event, "changed": True}


# ---- handing the edit to DaVinci Resolve ---------------------------------------------------------

def _exists(key: str) -> bool:
    try:
        c.s3().head_object(Bucket=c.MEDIA_BUCKET, Key=key)
        return True
    except Exception:  # noqa: BLE001
        return False


def _voice(p: dict, prefix: str, gain: float, seconds: float) -> str:
    """The cleaned voiceover at its level, as a WAV. Kept, so a rebuild with the same settings reuses it."""
    src = p["voiceover"]["key"]
    name = f"{os.path.basename(src)}_{round(gain * 1000)}_{round(seconds * 1000)}"
    key = f"{prefix}/sound/voiceover-{name}.wav"
    if not _exists(key):
        wd = _workdir()
        try:
            out = os.path.join(wd, "voice.wav")
            try:
                ffmpeg.voice_wav(_download(src, os.path.join(wd, "voice.bin")), out, gain, seconds)
            except ffmpeg.FfmpegError as e:
                log.warning("voiceover unreadable: %s", e)
                raise ValueError("The voiceover could not be read. Record it again.") from None
            c.s3().upload_file(out, c.MEDIA_BUCKET, key, ExtraArgs={"ContentType": "audio/wav"})
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    return key


def _clip_sound(cl: dict, prefix: str, gain: float) -> str:
    """A clip's own sound at another level, as a WAV. Kept, like the voiceover."""
    key = f"{prefix}/sound/{cl['id']}_{round(gain * 1000)}.wav"
    if not _exists(key):
        wd = _workdir()
        try:
            src = _download(cl["key"], os.path.join(wd, "src" + os.path.splitext(cl["key"])[1]))
            out = os.path.join(wd, "sound.wav")
            ffmpeg.clip_wav(src, out, gain)
            c.s3().upload_file(out, c.MEDIA_BUCKET, key, ExtraArgs={"ContentType": "audio/wav"})
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    return key


def _has_audio(cl: dict) -> bool:
    if cl.get("hasAudio") is None:  # a clip from before this was measured
        wd = _workdir()
        try:
            cl["hasAudio"] = ffmpeg.probe(_download(cl["key"], os.path.join(wd, "src")))["hasAudio"]
        finally:
            shutil.rmtree(wd, ignore_errors=True)
    return bool(cl["hasAudio"])


def dispatch(event: dict) -> dict:
    """Sets the sound levels, then queues the edit for the person's computer."""
    uid, pid = event["userId"], event["projectId"]
    p = store.get(uid, pid)
    prefix = store.media_prefix(uid, pid)
    uploaded = {cl["id"]: cl for cl in _uploaded_clips(p)}
    edl = normalize(p["edl"], {k: v.get("duration") for k, v in uploaded.items()})
    gains, segments = edl["audio"], edl["segments"]
    voiceover = None
    if p.get("voiceover"):
        _save(event, stage="voiceover")
        voiceover = _voice(p, prefix, gains["voiceoverGain"], total_duration(segments))
    level = gains["originalGain"] * (DUCK if voiceover else 1)
    heard = {s["clipId"] for s in segments if speed_of(s) == 1.0}  # timelapses are silent
    clips = []
    for cid in dict.fromkeys(s["clipId"] for s in segments):
        cl = uploaded[cid]
        sound = _clip_sound(cl, prefix, level) if level != 1 and cid in heard and _has_audio(cl) else None
        clips.append({**{k: cl.get(k) for k in ("id", "key", "filename", "width", "height", "duration")},
                      "ext": os.path.splitext(cl["key"])[1].lstrip(".") or "mp4",
                      "hasAudio": _has_audio(cl), "audioKey": sound})
    job_id = c.new_id()
    # The project names the job first: a job no project waits for is never handed out.
    p = _save(event, edl=edl, stage="waiting", progress=None, jobId=job_id)
    resolve_link.add_job(uid, {
        "id": job_id, "projectId": pid, "runId": event.get("runId"), "title": p["title"],
        "edl": edl, "ops": ops.clean(p.get("ops")), "clips": clips, "voiceoverKey": voiceover,
        "uploadKey": f"uploads/{uid}/{pid}/{job_id}.mp4", "corrected": bool(event.get("again")),
    })
    resolve_link.hurry(uid)
    return {**event, "jobId": job_id}


# ---- the finished video --------------------------------------------------------------------------

def _warnings(result: dict, saved_ops: list[dict], segments: list[dict]) -> list[str]:
    """What DaVinci Resolve could not do, in plain words."""
    number = {s["id"]: i for i, s in enumerate(segments, 1)}
    out = list(result.get("warnings") or [])
    for r in result.get("ops") or []:
        if r["ok"] or not 0 <= r["index"] < len(saved_ops):
            continue
        op = saved_ops[r["index"]]
        where = f" on shot {number[op['shot']]}" if op.get("shot") in number else ""
        out.append(f"{op.get('call') or op.get('tool')}{where} did not work: "
                   f"{r.get('error') or 'DaVinci Resolve gave no reason.'}")
    return list(dict.fromkeys(out))[:MAX_WARNINGS]


def _discard(*keys: str) -> None:
    for key in keys:
        try:
            c.s3().delete_object(Bucket=c.MEDIA_BUCKET, Key=key)
        except Exception:  # noqa: BLE001
            log.warning("could not delete %s", key)


def finish(event: dict) -> dict:
    """The computer sent the video: check it, set the final loudness, and let the AI look at it once."""
    uid, pid = event["userId"], event["projectId"]
    p = _save(event, stage="checking", progress=None)
    job = resolve_link.get_job(uid, event["jobId"])
    if not job or p.get("jobId") != job["id"]:
        raise store.Replaced("This work was replaced.")
    prefix, edl, saved_ops = store.media_prefix(uid, pid), p["edl"], ops.clean(p.get("ops"))
    expected = total_duration(edl["segments"])
    wd = _workdir()
    try:
        raw = _download(job["uploadKey"], os.path.join(wd, "upload.mp4"))
        try:
            info = ffmpeg.check_video(raw)
        except ffmpeg.FfmpegError as e:
            log.warning("bad video from the computer: %s", e)
            raise ValueError("The video from DaVinci Resolve is damaged. Please try again.") from None
        if abs(info["duration"] - expected) > max(1.0, expected * 0.1):
            raise ValueError(f"DaVinci Resolve made a video of {info['duration']:.0f} s instead of "
                             f"{expected:.0f} s. Please try again.")
        out, poster = os.path.join(wd, "final.mp4"), os.path.join(wd, "poster.jpg")
        ffmpeg.master(raw, out, info["hasAudio"])
        ffmpeg.poster(out, info["duration"], poster)
        version = c.new_id()
        key, poster_key = f"{prefix}/renders/{version}.mp4", f"{prefix}/renders/{version}.jpg"
        c.s3().upload_file(out, c.MEDIA_BUCKET, key, ExtraArgs={"ContentType": "video/mp4"})
        c.s3().upload_file(poster, c.MEDIA_BUCKET, poster_key, ExtraArgs={"ContentType": "image/jpeg"})
        render = {"key": key, "posterKey": poster_key, "duration": round(info["duration"], 3),
                  "renderedAt": c.now_iso()}
        sheet = None
        try:
            sheet = _make_sheet(out, info["duration"], wd)
            sheet_key = f"{prefix}/renders/{version}-sheet.jpg"
            c.s3().put_object(Bucket=c.MEDIA_BUCKET, Key=sheet_key, Body=sheet[0], ContentType="image/jpeg")
            render["sheet"] = {"key": sheet_key, **sheet[1]}
        except Exception:  # noqa: BLE001 - only the AI looks at this picture
            log.warning("no timeline image of the new video", exc_info=True)
    finally:
        shutil.rmtree(wd, ignore_errors=True)
    warnings = _warnings(job.get("result") or {}, saved_ops, edl["segments"])
    try:
        p = _save(event, render=render, warnings=warnings)
    except store.Replaced:
        # Cancelled, or the whole project was deleted, while the file was made: nothing points at it.
        _discard(key, poster_key, f"{prefix}/renders/{version}-sheet.jpg", job["uploadKey"])
        raise
    # This video and its edit are good from here on: what comes next goes back to them when it fails.
    store.keep_for_undo(uid, p, event.get("runId"))
    _discard(job["uploadKey"])

    turn = None
    if p.get("runMode") in ("generate", "prompt") and not job.get("corrected") and sheet:
        turn = _look(uid, p, prefix, sheet)
    said = {}
    if turn and turn.reply and (turn.changed or p["runMode"] == "prompt"):
        said["messages"] = store.with_message(p, store.message("assistant", turn.reply, ai.name_of(turn.model)))
    if turn and turn.changed:
        _save(event, edl=turn.edl, ops=turn.ops, jobId=None, **said)
        return {**event, "again": True}
    _save(event, status="ready", stage=None, progress=None, error=None, runId=None, jobId=None, **said)
    resolve_link.relax(uid)
    return {**event, "again": False}


def _look(uid: str, p: dict, prefix: str, sheet: tuple[bytes, dict]):
    """The AI's one look at the finished video. When that fails or takes too long, the video is fine as it is."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        asked = next((m["text"] for m in reversed(p.get("messages") or []) if m["role"] == "user"), "")
        asked = asked if p.get("runMode") == "prompt" else ""
        model = ai.user_model(uid)
        job = pool.submit(lambda: editor.review(model, asked, _material(p, prefix), sheet))
        return job.result(timeout=CHECK_SECONDS)
    except Exception:  # noqa: BLE001 - a timeout too
        log.warning("the AI check failed, the video is accepted", exc_info=True)
        return None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def fail(event: dict) -> dict:
    uid, pid = event["userId"], event["projectId"]
    cause = event.get("error", {}).get("Cause", "")
    try:
        detail = json.loads(cause)
        msg = detail.get("errorMessage", "") if detail.get("errorType") in SPOKEN else ""
    except (ValueError, AttributeError):
        msg = ""
    friendly = msg if msg and len(msg) < 300 and "\n" not in msg else "Something went wrong while making the video. Please try again."
    p = store.get(uid, pid)
    try:
        store.end_run(uid, pid, event.get("runId"), friendly)
    except store.Replaced:
        return event  # cancelled, or newer work took over: nothing to report
    resolve_link.cancel_job(uid, p.get("jobId"))
    resolve_link.relax(uid)
    return event


def _social(name):
    def run(event):
        from . import social
        return getattr(social, name)(event)
    return run


TASKS = {"prepare": prepare, "check": check, "plan": plan, "revise": revise, "dispatch": dispatch,
         "finish": finish, "fail": fail,
         "publish": _social("publish_task"), "collect_stats": _social("collect_all"), "learn": _social("learn_all")}


def handler(event, _context):
    log.info("task %s project %s", event.get("task"), event.get("projectId"))
    return TASKS[event["task"]](event)
