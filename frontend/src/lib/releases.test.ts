import { describe, expect, it } from "vitest";
import { RELEASES, forViewer, isNewBuild, unseenReleases, type Release } from "./releases";

const r = (id: string): Release => ({ id, date: "2026-12-15", title: id, changes: [{ kind: "added", text: id }] });
const list = [r("c"), r("b"), r("a")];

describe("release notes", () => {
  it("are newest first with unique ids and at least one change each", () => {
    const ids = RELEASES.map((x) => x.id);
    expect(new Set(ids).size).toBe(ids.length);
    expect([...ids].sort().reverse()).toEqual(ids);
    for (const x of RELEASES) expect(x.changes.length).toBeGreaterThan(0);
  });

  it("show only what is newer than the last seen release", () => {
    expect(unseenReleases("a", list).map((x) => x.id)).toEqual(["c", "b"]);
    expect(unseenReleases("c", list)).toEqual([]);
  });

  it("stay quiet on a first visit and show the latest for an unknown id", () => {
    expect(unseenReleases(null, list)).toEqual([]);
    expect(unseenReleases("gone", list).map((x) => x.id)).toEqual(["c"]);
  });

  it("offer an update only when a deployed build differs", () => {
    expect(isNewBuild("def", "abc")).toBe(true);
    expect(isNewBuild("abc", "abc")).toBe(false);
    expect(isNewBuild(undefined, "abc")).toBe(false);
    expect(isNewBuild("def", "dev")).toBe(false);
  });

  it("hide admin-only changes from everyone else", () => {
    const mixed: Release[] = [
      { id: "b", date: "2026-12-16", title: "b", changes: [{ kind: "added", text: "admin", ownerOnly: true }] },
      { id: "a", date: "2026-12-16", title: "a", changes: [{ kind: "added", text: "all" }, { kind: "added", text: "admin", ownerOnly: true }] },
    ];
    expect(forViewer(mixed, true)).toEqual(mixed);
    expect(forViewer(mixed, false)).toEqual([{ ...mixed[1], changes: [{ kind: "added", text: "all" }] }]);
  });
});
