import { describe, expect, it } from "vitest";
import { href, parseHash } from "./router";

describe("parseHash", () => {
  it("reads every screen", () => {
    expect(parseHash("")).toEqual({ name: "home" });
    expect(parseHash("#/v/abc-1")).toEqual({ name: "project", id: "abc-1" });
    expect(parseHash("#/stats")).toEqual({ name: "stats" });
    expect(parseHash("#/users")).toEqual({ name: "users" });
    expect(parseHash("#/settings")).toEqual({ name: "settings", connected: undefined, error: undefined });
  });
  it("reads the OAuth return values on settings", () => {
    expect(parseHash("#/settings?connected=tiktok")).toMatchObject({ name: "settings", connected: "tiktok" });
    expect(parseHash("#/settings?error=Access%20was%20denied")).toMatchObject({ error: "Access was denied" });
  });
  it("round-trips through href", () => {
    expect(parseHash(href({ name: "stats" }))).toEqual({ name: "stats" });
    expect(parseHash(href({ name: "project", id: "p1" }))).toEqual({ name: "project", id: "p1" });
  });
});
