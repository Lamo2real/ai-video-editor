import { describe, expect, it, vi } from "vitest";
import { ApiError, createHttpApi } from "./client";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("createHttpApi", () => {
  it("sends the bearer token and parses lists", async () => {
    const fetchImpl = vi.fn(async () => json(200, { projects: [{ id: "p1" }] }));
    const api = createHttpApi("/api", async () => "tok", fetchImpl as unknown as typeof fetch);
    expect(await api.listProjects()).toEqual([{ id: "p1" }]);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/projects");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("refreshes the token once on 401 and retries", async () => {
    const fetchImpl = vi.fn().mockResolvedValueOnce(json(401, {})).mockResolvedValueOnce(json(200, { id: "p1" }));
    const getToken = vi.fn(async (force?: boolean) => (force ? "fresh" : "stale"));
    const api = createHttpApi("/api", getToken, fetchImpl as unknown as typeof fetch);
    expect(await api.getProject("p1")).toEqual({ id: "p1" });
    expect(getToken).toHaveBeenLastCalledWith(true);
    expect(((fetchImpl.mock.calls[1] as [string, RequestInit])[1].headers as Record<string, string>).Authorization).toBe("Bearer fresh");
  });

  it("surfaces the server's error message", async () => {
    const fetchImpl = vi.fn(async () => json(400, { error: "Add at least one clip first." }));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    const err = await api.generate("p1").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.message).toBe("Add at least one clip first.");
    expect(err.status).toBe(400);
  });

  it("saves the brief and handles the example video", async () => {
    const fetchImpl = vi.fn(async () => json(200, { id: "p1", uploadUrl: "https://s3/put" }));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    await api.setBrief("p1", "Football highlights");
    await api.startReference("p1", new File(["ab"], "style.mp4", { type: "video/mp4" }));
    await api.completeReference("p1", 12.5);
    await api.deleteReference("p1");
    const calls = fetchImpl.mock.calls as unknown as [string, RequestInit][];
    expect(calls.map(([u, i]) => `${i.method} ${u}`)).toEqual([
      "PATCH /api/projects/p1",
      "POST /api/projects/p1/reference",
      "POST /api/projects/p1/reference/complete",
      "DELETE /api/projects/p1/reference",
    ]);
    expect(JSON.parse(String(calls[0][1].body))).toEqual({ brief: "Football highlights" });
    expect(JSON.parse(String(calls[1][1].body))).toEqual({ filename: "style.mp4", contentType: "video/mp4", size: 2 });
    expect(JSON.parse(String(calls[2][1].body))).toEqual({ duration: 12.5 });
  });

  it("sends clip metadata when adding a clip", async () => {
    const fetchImpl = vi.fn(async () => json(200, { clip: { id: "c1" }, uploadUrl: "https://s3/put" }));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    const file = new File(["abc"], "IMG_0001.MOV", { type: "video/quicktime" });
    await api.addClip("p1", file);
    const body = JSON.parse(String((fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1].body));
    expect(body).toEqual({ filename: "IMG_0001.MOV", contentType: "video/quicktime", size: 3 });
  });
});

describe("createHttpApi, Phase 2", () => {
  const setup = (body: unknown) => {
    const fetchImpl = vi.fn(async () => json(200, body));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    const call = (i = 0) => {
      const [url, init] = fetchImpl.mock.calls[i] as unknown as [string, RequestInit];
      return { url, method: init.method, body: init.body ? JSON.parse(String(init.body)) : undefined };
    };
    return { api, call };
  };

  it("lists connections", async () => {
    const { api, call } = setup({ connections: [{ platform: "youtube", status: "connected" }] });
    expect(await api.listConnections()).toEqual([{ platform: "youtube", status: "connected" }]);
    expect(call()).toMatchObject({ url: "/api/connections", method: "GET" });
  });

  it("starts a connection and returns the authorize URL", async () => {
    const { api, call } = setup({ authorizeUrl: "https://accounts.example/auth" });
    expect(await api.startConnection("tiktok")).toEqual({ authorizeUrl: "https://accounts.example/auth" });
    expect(call()).toMatchObject({ url: "/api/connections/tiktok/start", method: "POST" });
  });

  it("disconnects and returns the new list", async () => {
    const { api, call } = setup({ connections: [] });
    expect(await api.disconnect("instagram")).toEqual([]);
    expect(call()).toMatchObject({ url: "/api/connections/instagram", method: "DELETE" });
  });

  it("publishes with platforms and caption", async () => {
    const { api, call } = setup({ id: "p1", publications: [] });
    await api.publish("p1", ["youtube", "tiktok"], "Hello #tag");
    expect(call()).toEqual({ url: "/api/projects/p1/publish", method: "POST", body: { platforms: ["youtube", "tiktok"], caption: "Hello #tag" } });
  });

  it("reads stats and insights", async () => {
    const { api, call } = setup({ text: "Short shots win", updatedAt: null });
    expect(await api.getInsights()).toEqual({ text: "Short shots win", updatedAt: null });
    expect(call()).toMatchObject({ url: "/api/insights", method: "GET" });
    await api.getStats();
    expect(call(1)).toMatchObject({ url: "/api/stats", method: "GET" });
  });
});

describe("createHttpApi, DaVinci Resolve", () => {
  it("reads, pairs and removes the connection, and sends prompts", async () => {
    const fetchImpl = vi.fn(async () => json(200, { status: "connected" }));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    expect(await api.getResolve()).toEqual({ status: "connected" });
    await api.pairResolve();
    await api.disconnectResolve();
    await api.prompt("p1", "Warmer colors");
    await api.cancel("p1");
    const calls = fetchImpl.mock.calls as unknown as [string, RequestInit][];
    expect(calls.map(([u, i]) => `${i.method} ${u}`)).toEqual([
      "GET /api/resolve",
      "POST /api/resolve/pair",
      "DELETE /api/resolve",
      "POST /api/projects/p1/prompt",
      "POST /api/projects/p1/cancel",
    ]);
    expect(JSON.parse(String(calls[3][1].body))).toEqual({ text: "Warmer colors" });
  });
});
