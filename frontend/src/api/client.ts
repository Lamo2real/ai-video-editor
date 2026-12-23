import { ACT_AS_HEADER, actingAs } from "../lib/actingAs";
import type { Api, AppUser, Clip, Connection, Edl, Project } from "./types";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

type TokenSource = (force?: boolean) => Promise<string>;

export function createHttpApi(base: string, getToken: TokenSource, fetchImpl: typeof fetch = (...a) => fetch(...a)): Api {
  async function request<T>(method: string, path: string, body?: unknown, retried = false): Promise<T> {
    const token = await getToken(retried);
    const who = actingAs();
    let res: Response;
    try {
      res = await fetchImpl(`${base}${path}`, {
        method,
        headers: {
          Authorization: `Bearer ${token}`,
          ...(who ? { [ACT_AS_HEADER]: who } : {}),
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw new ApiError("No connection. Check your internet and try again.", 0);
    }
    // A 401 usually means the token expired early: refresh once and retry.
    if (res.status === 401 && !retried) return request<T>(method, path, body, true);
    const data = (await res.json().catch(() => ({}))) as Record<string, unknown>;
    if (!res.ok) {
      throw new ApiError(typeof data.error === "string" ? data.error : "Something went wrong. Try again.", res.status);
    }
    return data as T;
  }

  const p = (id: string) => `/projects/${encodeURIComponent(id)}`;

  return {
    listProjects: async () => (await request<{ projects: Project[] }>("GET", "/projects")).projects,
    createProject: (title) => request("POST", "/projects", { title }),
    getProject: (id) => request("GET", p(id)),
    renameProject: (id, title) => request("PATCH", p(id), { title }),
    deleteProject: async (id) => {
      await request("DELETE", p(id));
    },
    addClip: (id, file) =>
      request<{ clip: Clip; uploadUrl: string }>("POST", `${p(id)}/clips`, {
        filename: file.name,
        contentType: file.type || "video/mp4",
        size: file.size,
      }),
    completeClip: (id, clipId, duration) =>
      request("POST", `${p(id)}/clips/${encodeURIComponent(clipId)}/complete`, duration ? { duration } : {}),
    reorderClips: (id, clipIds) => request("PUT", `${p(id)}/clips/order`, { clipIds }),
    deleteClip: (id, clipId) => request("DELETE", `${p(id)}/clips/${encodeURIComponent(clipId)}`),
    generate: (id) => request("POST", `${p(id)}/generate`),
    saveEdl: (id, edl: Edl) => request("PUT", `${p(id)}/edl`, { edl }),
    render: (id) => request("POST", `${p(id)}/render`),
    prompt: (id, text) => request("POST", `${p(id)}/prompt`, { text }),
    cancel: (id) => request("POST", `${p(id)}/cancel`),
    startVoiceover: (id, contentType) => request("POST", `${p(id)}/voiceover`, { contentType }),
    completeVoiceover: (id) => request("POST", `${p(id)}/voiceover/complete`),
    deleteVoiceover: (id) => request("DELETE", `${p(id)}/voiceover`),
    setBrief: (id, brief) => request("PATCH", p(id), { brief }),
    startReference: (id, file) =>
      request("POST", `${p(id)}/reference`, {
        filename: file.name,
        contentType: file.type || "video/mp4",
        size: file.size,
      }),
    completeReference: (id, duration) =>
      request("POST", `${p(id)}/reference/complete`, duration ? { duration } : {}),
    deleteReference: (id) => request("DELETE", `${p(id)}/reference`),
    getResolve: () => request("GET", "/resolve"),
    pairResolve: () => request("POST", "/resolve/pair"),
    disconnectResolve: () => request("DELETE", "/resolve"),
    listConnections: async () => (await request<{ connections: Connection[] }>("GET", "/connections")).connections,
    startConnection: (platform) => request("POST", `/connections/${encodeURIComponent(platform)}/start`),
    disconnect: async (platform) =>
      (await request<{ connections: Connection[] }>("DELETE", `/connections/${encodeURIComponent(platform)}`)).connections,
    publish: (id, platforms, caption) => request("POST", `${p(id)}/publish`, { platforms, caption }),
    getStats: () => request("GET", "/stats"),
    getInsights: () => request("GET", "/insights"),
    getModels: () => request("GET", "/models"),
    selectModel: (id) => request("PUT", "/models/selected", { model: id }),
    getMe: () => request("GET", "/me"),
    listUsers: async () => (await request<{ users: AppUser[] }>("GET", "/users")).users,
    addUser: (email, name) => request("POST", "/users", { email, name }),
    renameUser: (email, name) => request("PATCH", `/users/${encodeURIComponent(email)}`, { name }),
    resendInvite: (email) => request("POST", `/users/${encodeURIComponent(email)}/invite`),
    setUserEnabled: (email, enabled) => request("PATCH", `/users/${encodeURIComponent(email)}`, { enabled }),
    removeUser: async (email) => {
      await request("DELETE", `/users/${encodeURIComponent(email)}`);
    },
    upload: (url, file, contentType, onProgress) => xhrPut(url, file, contentType, onProgress),
  };
}

export function xhrPut(url: string, file: Blob, contentType: string, onProgress: (f: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) onProgress(e.loaded / e.total);
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? (onProgress(1), resolve())
        : reject(new ApiError("The upload did not finish. Try again.", xhr.status));
    xhr.onerror = () => reject(new ApiError("The upload stopped. Check your internet and try again.", 0));
    xhr.send(file);
  });
}
