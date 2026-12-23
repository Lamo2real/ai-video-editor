import { describe, expect, it } from "vitest";
import type { Edl } from "../api/types";
import { followServer, isSendKey, sameEdl } from "./draft";

const edl = (gain: number) => ({ version: 1, segments: [], captions: [], audio: { originalGain: gain } }) as unknown as Edl;

describe("followServer", () => {
  it("takes the new edit when nothing was changed by hand", () => {
    const server = edl(3);
    const next = followServer(edl(1), edl(1), server);
    expect(next).toEqual(server);
    expect(next).not.toBe(server);
  });
  it("never drops unsaved hand edits", () => {
    const mine = edl(2);
    expect(followServer(mine, edl(1), edl(3))).toBe(mine);
  });
  it("handles a first edit", () => {
    expect(followServer(null, null, edl(1))).toEqual(edl(1));
    expect(sameEdl(null, edl(1))).toBe(false);
  });
});

describe("isSendKey", () => {
  it("sends on Enter only", () => {
    expect(isSendKey({ key: "Enter", shiftKey: false })).toBe(true);
    expect(isSendKey({ key: "Enter", shiftKey: true })).toBe(false);
    expect(isSendKey({ key: "Enter", shiftKey: false, isComposing: true })).toBe(false);
    expect(isSendKey({ key: "a", shiftKey: false })).toBe(false);
  });
});
