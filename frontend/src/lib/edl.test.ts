import { describe, expect, it } from "vitest";
import type { Edl, Segment } from "../api/types";
import { clampSegment, moveItem, segmentLength, totalDuration, validateEdl, withSpeed, withZoomStrength, zoomStrength } from "./edl";

const seg = (over: Partial<Segment> = {}): Segment => ({
  id: "s1", clipId: "c1", in: 0, out: 1.5, zoom: { from: 1, to: 1.1, x: 0.5, y: 0.5 }, sfx: null, ...over,
});

const edl = (segments: Segment[]): Edl => ({
  version: 1, width: 1080, height: 1920, fps: 30, segments, captions: [],
  audio: { originalGain: 1, voiceoverGain: 1, sfxGain: 0.7 },
});

describe("clampSegment", () => {
  it("caps a shot at 2 seconds", () => {
    expect(clampSegment(seg({ in: 1, out: 4 }), 10)).toMatchObject({ in: 1, out: 3 });
  });
  it("keeps the shot inside the clip", () => {
    expect(clampSegment(seg({ in: 4.9, out: 6 }), 5)).toMatchObject({ in: 4.7, out: 5 });
  });
  it("keeps zoom in range", () => {
    expect(clampSegment(seg({ zoom: { from: 0.5, to: 3, x: 0.5, y: 0.5 } }), 5).zoom).toMatchObject({ from: 1, to: 1.4 });
  });
});

describe("validateEdl", () => {
  it("accepts a valid edit", () => {
    expect(validateEdl(edl([seg()]), new Set(["c1"]))).toEqual([]);
  });
  it("flags long shots, missing clips and empty edits", () => {
    expect(validateEdl(edl([seg({ out: 2.5 })]), new Set(["c1"]))[0].message).toMatch(/2 seconds/);
    expect(validateEdl(edl([seg()]), new Set())[0].message).toMatch(/removed/);
    expect(validateEdl(edl([]), new Set())).toHaveLength(1);
  });
});

describe("helpers", () => {
  it("sums durations", () => {
    expect(totalDuration(edl([seg(), seg({ in: 2, out: 3.25 })]))).toBe(2.75);
  });
  it("moves items and ignores moves past the ends", () => {
    expect(moveItem([1, 2, 3], 0, 1)).toEqual([2, 1, 3]);
    expect(moveItem([1, 2, 3], 0, -1)).toEqual([1, 2, 3]);
  });
  it("round trips zoom strength", () => {
    expect(zoomStrength(withZoomStrength(seg(), 0.5))).toBe(0.5);
  });
});

describe("timelapse speed", () => {
  const base: Segment = { id: "s", clipId: "c", in: 2, out: 3.6, zoom: { from: 1, to: 1.06, x: 0.5, y: 0.5 }, sfx: null };
  it("counts on-screen time, not source time", () => {
    expect(segmentLength({ ...base, out: 18, speed: 8 })).toBe(2);
  });
  it("keeps the on-screen length when the speed changes", () => {
    const fast = withSpeed(base, 8, 60);
    expect(fast.speed).toBe(8);
    expect(fast.out - fast.in).toBeCloseTo(12.8);
    expect(segmentLength(withSpeed(fast, 1, 60))).toBeCloseTo(1.6);
  });
  it("fits inside the clip", () => {
    expect(withSpeed(base, 8, 10).out).toBe(10);
  });
});
