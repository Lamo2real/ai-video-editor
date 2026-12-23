import { describe, expect, it } from "vitest";
import type { ResolveConnection } from "../api/types";
import { STAGE_LABEL, computerHelp, kindOf, stageLabel, stagesFor } from "./stages";

const c = (over: Partial<ResolveConnection>) => ({ machine: "Studio Mac", problem: null, ...over }) as ResolveConnection;

describe("stages", () => {
  it("walks a new video from listening to checking", () => {
    expect(stagesFor("planning", "make")).toEqual([
      "transcribing", "planning", "waiting", "building", "rendering", "uploading", "checking",
    ]);
    expect(stagesFor("planning", "prompt")[0]).toBe("planning");
    expect(stagesFor("building", "render")[0]).toBe("waiting");
  });

  it("still shows a stage that is not on the usual path", () => {
    expect(stagesFor("voiceover", "render")[0]).toBe("voiceover");
    expect(stagesFor(null, "render")).toHaveLength(5);
  });

  it("has a label for every stage and one of its own for a prompt", () => {
    for (const s of stagesFor("voiceover", "make")) expect(STAGE_LABEL[s]).toBeTruthy();
    expect(stageLabel("planning", "prompt")).not.toBe(stageLabel("planning", "make"));
  });

  it("works out what is running after a reload", () => {
    expect(kindOf("waiting", false)).toBe("make");
    expect(kindOf("planning", true)).toBe("prompt");
    expect(kindOf("building", true)).toBe("render");
    expect(kindOf("voiceover", true)).toBe("voiceover");
  });

  it("says what to do when the computer is in the way", () => {
    expect(computerHelp("waiting", c({ status: "offline" }))).toMatch(/Studio Mac is offline/);
    expect(computerHelp("rendering", c({ status: "offline" }))).toMatch(/offline/);
    expect(computerHelp("waiting", c({ status: "needs_attention", problem: "Open Resolve." }))).toBe("Open Resolve.");
    expect(computerHelp("waiting", c({ status: "not_connected" }))).toMatch(/Connect it again/);
    expect(computerHelp("waiting", c({ status: "connected" }))).toBeNull();
    expect(computerHelp("planning", c({ status: "offline" }))).toBeNull();
    expect(computerHelp("waiting", null)).toBeNull();
  });
});
