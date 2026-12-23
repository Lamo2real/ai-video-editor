import { describe, expect, it } from "vitest";
import type { Clip, Project, ResolveConnection } from "../api/types";
import { STEPS, firstStep, isLinked, landing, reachable, stepState } from "./steps";

const clip = { status: "uploaded" } as Clip;
const render = {} as Project["render"];
const p = (over: Partial<Project> = {}) =>
  ({ clips: [clip], render: null, status: "draft", stage: null, publications: [], ...over }) as Project;

describe("steps", () => {
  it("puts DaVinci between Add clips and Make video", () => {
    expect(STEPS.map((s) => s.id).slice(0, 3)).toEqual(["clips", "davinci", "make"]);
  });

  it("counts a paired computer as connected even when it is offline", () => {
    const c = (status: ResolveConnection["status"]) => ({ status }) as ResolveConnection;
    expect(isLinked(null)).toBe(false);
    expect(isLinked(c("not_connected"))).toBe(false);
    expect(isLinked(c("offline"))).toBe(true);
    expect(isLinked(c("needs_attention"))).toBe(true);
  });

  it("opens a video where the person left off", () => {
    expect(firstStep(p({ clips: [] }), true)).toBe("clips");
    expect(firstStep(p(), false)).toBe("davinci");
    expect(firstStep(p(), true)).toBe("make");
    expect(firstStep(p({ status: "processing", stage: "building" }), false)).toBe("make");
    expect(firstStep(p({ status: "processing", stage: "planning", render }), true)).toBe("review");
    expect(firstStep(p({ status: "processing", stage: "voiceover", render }), true)).toBe("voiceover");
    expect(firstStep(p({ status: "ready", render }), false)).toBe("review");
  });

  it("keeps Make video out of reach until DaVinci Resolve is connected", () => {
    expect(reachable("make", p(), false)).toBe(false);
    expect(reachable("make", p(), true)).toBe(true);
    expect(reachable("make", p({ clips: [] }), true)).toBe(false);
    expect(reachable("davinci", p({ clips: [] }), false)).toBe(true);
    expect(landing("make", false)).toBe("davinci");
    expect(landing("make", true)).toBe("make");
  });

  it("keeps posting out of reach while the video is being made", () => {
    expect(reachable("publish", p({ render, status: "processing" }), true)).toBe(false);
    expect(reachable("review", p({ render, status: "processing" }), true)).toBe(true);
    expect(reachable("publish", p({ render, status: "ready" }), true)).toBe(true);
  });

  it("shows DaVinci as done only when it is connected", () => {
    expect(stepState("davinci", "make", true)).toBe("done");
    expect(stepState("davinci", "review", false)).toBe("todo");
    expect(stepState("davinci", "davinci", true)).toBe("current");
    expect(stepState("clips", "make", true)).toBe("done");
    expect(stepState("publish", "make", true)).toBe("todo");
  });
});
