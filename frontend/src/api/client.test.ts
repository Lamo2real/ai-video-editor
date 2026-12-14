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

  it("sends clip metadata when adding a clip", async () => {
    const fetchImpl = vi.fn(async () => json(200, { clip: { id: "c1" }, uploadUrl: "https://s3/put" }));
    const api = createHttpApi("/api", async () => "t", fetchImpl as unknown as typeof fetch);
    const file = new File(["abc"], "IMG_0001.MOV", { type: "video/quicktime" });
    await api.addClip("p1", file);
    const body = JSON.parse(String((fetchImpl.mock.calls[0] as unknown as [string, RequestInit])[1].body));
    expect(body).toEqual({ filename: "IMG_0001.MOV", contentType: "video/quicktime", size: 3 });
  });
});
