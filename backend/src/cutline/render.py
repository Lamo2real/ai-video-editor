"""Turn an EDL plus source clips into a finished 1080x1920 MP4 (pure code, no AI)."""
from __future__ import annotations

import os
import shutil
from concurrent.futures import ThreadPoolExecutor

from . import captions, ffmpeg, sfx
from .edl import speed_of, timeline, total_duration

FONTS_DIR = os.environ.get("FONTS_DIR", os.path.join(os.path.dirname(__file__), "..", "..", "assets", "fonts"))
W, H, FPS = 1080, 1920, 30

VOICE_CHAIN = ("highpass=f=80,afftdn=nf=-25,acompressor=threshold=-20dB:ratio=3:attack=5:release=80,"
               "loudnorm=I=-16:TP=-1.5:LRA=11")


PUNCH = 0.15  # zoom changes bigger than this are punch-ins; smaller ones are drifts
GRADE = "eq=contrast=1.04:saturation=1.06:gamma=0.99"  # one restrained look across every shot


TFRAMES = 4  # a transition touches the last 4 frames of one shot and the first 4 of the next (~0.13 s each)


def _zoom_expr(z_from: float, z_to: float, frames: int, head: str = "cut", tail: str = "cut") -> str:
    """Punch-ins ease out (cubic) so they land fast and settle. Drifts ease in and out (smoothstep),
    so slow pushes, pull-outs and timelapse drifts glide instead of starting with a jolt.
    A "zoom" transition rushes into the end of the outgoing shot and lands the next one from close up."""
    n = max(1, frames - 1)
    t = f"min(1,on/{n})"
    curve = f"(1-pow(1-{t},3))" if abs(z_to - z_from) > PUNCH else f"({t}*{t}*(3-2*{t}))"
    expr = f"{z_from}+({z_to}-{z_from})*{curve}"
    k = min(TFRAMES, max(1, frames // 3))
    if tail == "zoom":
        expr += f"+if(gte(on,{frames - k}),pow((on-{frames - k}+1)/{k},2)*0.4,0)"
    if head == "zoom":
        expr += f"+if(lt(on,{k}),pow(1-on/{k},2)*0.4,0)"
    return expr


def _transition_filters(frames: int, dur: float, head: str, tail: str) -> str:
    """Whip: a hard horizontal motion blur across the cut (the whoosh peaks right on it).
    Dip: a quick fade through black, for time passing or a change of place."""
    k = min(TFRAMES, max(1, frames // 3))
    d = k / FPS
    out = []
    if head == "whip":
        out.append(f"gblur=sigma=45:sigmaV=0.5:steps=2:enable='lt(n,{k})'")
    if tail == "whip":
        out.append(f"gblur=sigma=45:sigmaV=0.5:steps=2:enable='gte(n,{frames - k})'")
    if head == "dip":
        out.append(f"fade=t=in:st=0:d={d:.3f}")
    if tail == "dip":
        out.append(f"fade=t=out:st={max(0.0, dur - d):.3f}:d={d:.3f}")
    return "".join("," + f for f in out)


def _crop_x(seg: dict) -> float:
    try:
        return min(1.0, max(0.0, float(seg.get("cropX", 0.5))))
    except (TypeError, ValueError):
        return 0.5


def render_segment(seg: dict, src: str, has_audio: bool, out: str, tail: str = "cut") -> None:
    """tail: how the NEXT shot connects to this one (its "transition"), so the effect spans the cut."""
    speed = speed_of(seg)
    span = seg["out"] - seg["in"]
    dur = span / speed
    frames = max(1, round(dur * FPS))
    z = seg["zoom"]
    head = seg.get("transition") or "cut"
    # Timelapse: compress time before resampling to 30 fps; its sound is dropped (sped-up audio is noise).
    fast = f"setpts=(PTS-STARTPTS)/{speed}," if speed > 1 else ""
    has_audio = has_audio and speed == 1.0
    vf = (f"{fast}fps={FPS},scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,"
          # cropX slides the 9:16 window across a wider source (0.5 = centre), to follow the action.
          f"crop={W * 2}:{H * 2}:x='(iw-ow)*{_crop_x(seg)}':y='(ih-oh)/2',setsar=1,"
          f"zoompan=z='{_zoom_expr(z['from'], z['to'], frames, head, tail)}':d=1:s={W}x{H}:fps={FPS}:"
          f"x='(iw-iw/zoom)*{z['x']}':y='(ih-ih/zoom)*{z['y']}'"
          f"{_transition_filters(frames, dur, head, tail)},format=yuv420p")
    args = ["-ss", f"{seg['in']:.3f}", "-t", f"{span:.3f}", "-i", src]
    if not has_audio:
        args += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    args += ["-vf", vf, "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
             "-af", f"aresample=48000,apad,atrim=0:{dur:.3f}", "-ac", "2",
             "-frames:v", str(frames),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-c:a", "pcm_s16le", out]
    ffmpeg.run(args)


def render(edl: dict, sources: dict[str, dict], workdir: str, out_path: str,
           voiceover: str | None = None) -> dict:
    """sources: clipId -> {"path", "hasAudio"}. Returns {"duration", "poster"}."""
    segs = edl["segments"]
    parts = [os.path.join(workdir, f"seg_{i:03d}.mov") for i in range(len(segs))]
    tails = [(segs[i + 1].get("transition") or "cut") if i + 1 < len(segs) else "cut" for i in range(len(segs))]
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 2)) as pool:
        list(pool.map(lambda a: render_segment(a[0], sources[a[0]["clipId"]]["path"],
                                               sources[a[0]["clipId"]]["hasAudio"], a[1], a[2]),
                      zip(segs, parts, tails)))
    concat_list = os.path.join(workdir, "concat.txt")
    with open(concat_list, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    joined = os.path.join(workdir, "joined.mov")
    ffmpeg.run(["-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", joined])

    total = total_duration(segs)
    gains = edl["audio"]
    inputs = ["-i", joined]
    filters = []
    vf = "[0:v]"
    if edl.get("captions"):
        # Relative names (ffmpeg runs in workdir) keep filter-graph escaping trivial on every OS.
        with open(os.path.join(workdir, "captions.ass"), "w", encoding="utf-8") as f:
            f.write(captions.build_ass(edl["captions"]))
        shutil.copytree(FONTS_DIR, os.path.join(workdir, "fonts"), dirs_exist_ok=True)
        filters.append(f"[0:v]{GRADE},ass=captions.ass:fontsdir=fonts[v]")
    else:
        filters.append(f"[0:v]{GRADE}[v]")
    vf = "[v]"

    mix = []
    filters.append(f"[0:a]volume={gains['originalGain']}[orig]")
    idx = 1
    if voiceover:
        inputs += ["-i", voiceover]
        filters.append(f"[{idx}:a]aresample=48000,{VOICE_CHAIN},atrim=0:{total:.3f},"
                       f"volume={gains['voiceoverGain']},asplit=2[vo][vokey]")
        # Duck the original sound under the voice.
        filters.append("[orig][vokey]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[origd]")
        mix += ["[origd]", "[vo]"]
        idx += 1
    else:
        mix.append("[orig]")

    for (seg, t0) in timeline(segs):
        name = seg.get("sfx")
        if not name:
            continue
        start = t0 - sfx.peak(name)
        inputs += ["-i", sfx.path_for(name, workdir)]
        trim = f"atrim=start={-start:.3f}," if start < 0 else ""
        delay = int(max(0.0, start) * 1000)
        filters.append(f"[{idx}:a]{trim}asetpts=PTS-STARTPTS,adelay={delay}|{delay},"
                       f"volume={gains['sfxGain']}[s{idx}]")
        mix.append(f"[s{idx}]")
        idx += 1

    filters.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,"
                   f"loudnorm=I=-14:TP=-1.0:LRA=11,aresample=48000[a]")
    ffmpeg.run([*inputs, "-filter_complex", ";".join(filters), "-map", vf, "-map", "[a]",
                "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out_path], cwd=workdir)
    poster = os.path.join(workdir, "poster.jpg")
    ffmpeg.run(["-ss", f"{min(0.5, total / 2):.2f}", "-i", out_path, "-frames:v", "1",
                "-vf", "scale=540:-2", "-q:v", "3", poster])
    return {"duration": total, "poster": poster}
