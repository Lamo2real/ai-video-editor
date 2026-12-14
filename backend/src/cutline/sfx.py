"""Sound effects synthesized with ffmpeg, so there is nothing to license.

Each effect has a `peak`: the moment (seconds into the sound) that should land exactly on the cut.
"""
from __future__ import annotations

import os

from . import ffmpeg

EFFECTS = {
    # Air whoosh: pink noise swelling into the cut, then a fast tail.
    "whoosh": {
        "peak": 0.32,
        "graph": ("anoisesrc=color=pink:amplitude=0.9:duration=0.55:sample_rate=48000,"
                  "bandpass=f=1800:width_type=o:w=2.2,highpass=f=250,"
                  "afade=t=in:st=0:d=0.32:curve=exp,afade=t=out:st=0.32:d=0.23:curve=qsin,"
                  "volume=2.2"),
    },
    # Pop: short pitched click for punch-ins.
    "pop": {
        "peak": 0.0,
        "graph": ("aevalsrc='0.9*sin(2*PI*(520-1800*t)*t)*exp(-38*t)':s=48000:d=0.14,"
                  "lowpass=f=6000"),
    },
    # Riser: noise and a climbing tone that tops out on the cut.
    "riser": {
        "peak": 0.95,
        "graph": ("aevalsrc='0.35*sin(2*PI*(200+900*t*t)*t)+0.25*(random(0)*2-1)':s=48000:d=1.05,"
                  "bandpass=f=2500:width_type=o:w=3,afade=t=in:st=0:d=0.95:curve=exp,"
                  "afade=t=out:st=0.95:d=0.1"),
    },
}


def path_for(name: str, workdir: str) -> str:
    out = os.path.join(workdir, f"sfx_{name}.wav")
    if not os.path.exists(out):
        ffmpeg.run(["-f", "lavfi", "-i", EFFECTS[name]["graph"], "-ac", "2", out])
    return out


def peak(name: str) -> float:
    return EFFECTS[name]["peak"]
