import type { Caption, Edl, Segment } from "../api/types";

export const MAX_SEGMENT = 2.0;
export const MIN_SEGMENT = 0.3;
export const ZOOM_MIN = 1.0;
export const ZOOM_MAX = 1.4;
export const MAX_SPEED = 12;

export const speedOf = (s: Segment) => s.speed ?? 1;

const round = (n: number) => Math.round(n * 100) / 100;

export function segmentLength(s: Segment) {
  return round((s.out - s.in) / speedOf(s));
}

export function totalDuration(edl: Edl) {
  return round(edl.segments.reduce((sum, s) => sum + segmentLength(s), 0));
}

/** Keeps a segment inside its clip and within the 2 second house rule. */
export function clampSegment(s: Segment, clipDuration: number | null): Segment {
  const max = clipDuration ?? Infinity;
  let start = Math.max(0, Math.min(s.in, max - MIN_SEGMENT));
  let end = Math.min(max, Math.max(s.out, start + MIN_SEGMENT));
  if (end - start > MAX_SEGMENT * speedOf(s)) end = start + MAX_SEGMENT * speedOf(s);
  const zoom = {
    ...s.zoom,
    from: Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, s.zoom.from)),
    to: Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, s.zoom.to)),
  };
  start = round(start);
  end = round(end);
  return { ...s, in: start, out: end, zoom };
}

/** Changing the speed keeps the shot's start and fits the on-screen length within 2 seconds. */
export function withSpeed(s: Segment, speed: number, clipDuration: number | null): Segment {
  const sp = speed < 1.5 ? 1 : Math.min(MAX_SPEED, speed);
  const onScreen = Math.min(MAX_SEGMENT, Math.max(MIN_SEGMENT, segmentLength(s)));
  return clampSegment({ ...s, speed: sp, out: s.in + onScreen * sp }, clipDuration);
}

export function hasZoom(s: Segment) {
  return Math.abs(s.zoom.to - s.zoom.from) > 0.001 || s.zoom.from > 1.001;
}

/** Zoom strength 0..1 as shown in the editor, mapped to a push-in. */
export function zoomStrength(s: Segment) {
  return round((s.zoom.to - 1) / (ZOOM_MAX - 1));
}

export function withZoomStrength(s: Segment, strength: number): Segment {
  const to = round(1 + Math.max(0, Math.min(1, strength)) * (ZOOM_MAX - 1));
  return { ...s, zoom: { ...s.zoom, from: 1, to } };
}

export function moveItem<T>(list: T[], index: number, delta: number): T[] {
  const target = index + delta;
  if (target < 0 || target >= list.length) return list;
  const copy = list.slice();
  const [item] = copy.splice(index, 1);
  copy.splice(target, 0, item);
  return copy;
}

export type EdlProblem = { segmentId?: string; message: string };

export function validateEdl(edl: Edl, clipIds: Set<string>): EdlProblem[] {
  const problems: EdlProblem[] = [];
  if (edl.segments.length === 0) problems.push({ message: "Keep at least one shot in the video." });
  for (const s of edl.segments) {
    const len = segmentLength(s);
    if (!clipIds.has(s.clipId)) problems.push({ segmentId: s.id, message: "This shot uses a clip that was removed." });
    if (speedOf(s) < 1 || speedOf(s) > MAX_SPEED) problems.push({ segmentId: s.id, message: "Speed is out of range." });
    if (len <= 0) problems.push({ segmentId: s.id, message: "The end must be after the start." });
    else if (len > MAX_SEGMENT + 0.001) problems.push({ segmentId: s.id, message: "Shots can be at most 2 seconds long." });
    if (s.zoom.to < ZOOM_MIN || s.zoom.to > ZOOM_MAX) problems.push({ segmentId: s.id, message: "Zoom is out of range." });
  }
  return problems;
}

export function captionText(c: Caption) {
  return c.words.map((w) => w.text).join(" ");
}

export function formatSeconds(n: number) {
  return `${n.toFixed(1)} s`;
}
