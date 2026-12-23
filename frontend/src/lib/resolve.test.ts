import { afterEach, describe, expect, it, vi } from "vitest";
import type { ResolveConnection } from "../api/types";
import { deviceKind, hasHelper, helperPair, helperStatus, justPaired, pairCommand, resolveNote, resolveStatus } from "./resolve";

const c = (over: Partial<ResolveConnection>) =>
  ({ status: "connected", machine: "Studio Mac", connectedAt: "2026-12-23T10:00:00Z", problem: null, resolveVersion: null, ...over }) as ResolveConnection;

const setTauri = (invoke?: unknown) => ((globalThis as Record<string, unknown>).__TAURI__ = invoke ? { core: { invoke } } : undefined);
afterEach(() => setTauri());

describe("pairCommand", () => {
  it("builds the line for Mac, Linux and Windows", () => {
    expect(pairCommand("mac", "https://cut.example", "ABCD-EFGH")).toBe(
      "curl -fsSo cutline-link.pyz https://cut.example/cutline-link.pyz && python3 cutline-link.pyz pair ABCD-EFGH",
    );
    expect(pairCommand("linux", "https://cut.example/", "ABCD-EFGH")).toBe(pairCommand("mac", "https://cut.example", "ABCD-EFGH"));
    expect(pairCommand("windows", "https://cut.example", "ABCD-EFGH")).toBe(
      "curl.exe -fsSo cutline-link.pyz https://cut.example/cutline-link.pyz; py -3 cutline-link.pyz pair ABCD-EFGH",
    );
  });
});

describe("deviceKind", () => {
  it("tells computers from phones and tablets", () => {
    expect(deviceKind("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)")).toBe("mac");
    expect(deviceKind("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)", 5)).toBe("phone");
    expect(deviceKind("Mozilla/5.0 (Windows NT 10.0; Win64; x64)", 10)).toBe("windows");
    expect(deviceKind("Mozilla/5.0 (X11; Linux x86_64)")).toBe("linux");
    expect(deviceKind("Mozilla/5.0 (Linux; Android 15) Mobile")).toBe("phone");
  });
});

describe("connection status", () => {
  it("notices a new computer, also when one replaces another", () => {
    const none = c({ status: "not_connected", connectedAt: null });
    expect(justPaired(none, c({}))).toBe(true);
    expect(justPaired(c({ status: "offline" }), c({}))).toBe(false);
    expect(justPaired(c({ status: "offline" }), c({ connectedAt: "2026-12-23T11:00:00Z" }))).toBe(true);
    expect(justPaired(null, c({}))).toBe(false);
    expect(justPaired(c({}), none)).toBe(false);
  });
  it("uses plain words", () => {
    expect(resolveStatus(c({}))).toBe("Connected to Studio Mac");
    expect(resolveStatus(c({ status: "offline" }))).toBe("Studio Mac is offline");
    expect(resolveNote(c({ status: "needs_attention", problem: "Open it." }))).toBe("Open it.");
  });
});

describe("desktop helper", () => {
  it("hands over the code", async () => {
    const invoke = vi.fn(async () => undefined);
    setTauri(invoke);
    expect(hasHelper()).toBe(true);
    await helperPair("ABCD-EFGH");
    expect(invoke).toHaveBeenCalledWith("link_pair", { code: "ABCD-EFGH" });
  });
  it("passes on readable errors and explains an old app", async () => {
    setTauri(vi.fn(async () => Promise.reject("Python is missing.")));
    await expect(helperPair("x")).rejects.toThrow("Python is missing.");
    setTauri(vi.fn(async () => Promise.reject("Command link_pair not found")));
    await expect(helperPair("x")).rejects.toThrow(/too old/);
    expect(await helperStatus()).toBeNull();
  });
  it("is absent in a browser", async () => {
    expect(hasHelper()).toBe(false);
    await expect(helperPair("x")).rejects.toThrow(/too old/);
    expect(await helperStatus()).toBeNull();
  });
});
