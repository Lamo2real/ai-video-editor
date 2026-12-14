// In-memory backend for VITE_MOCK=1, so the whole flow can be clicked through without AWS.
import type { Api, Caption, Clip, Edl, Project, Segment } from "./types";
import { ApiError } from "./client";

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const uid = () => Math.random().toString(36).slice(2, 10);
const now = () => new Date().toISOString();

const SAMPLE_WORDS = [
  ["These", "are", "the", "NON-NEGOTIABLE", "items"],
  ["in", "my", "apartment"],
  ["Soft", "LIGHTING", "instead", "of", "bright", "overheads"],
  ["It", "changes", "THE", "WHOLE", "MOOD"],
];

export function createMockApi(): Api {
  const projects = new Map<string, Project>();
  const blobs = new Map<string, string>(); // upload key -> object URL
  const clone = <T>(v: T): T => structuredClone(v);

  function get(id: string) {
    const p = projects.get(id);
    if (!p) throw new ApiError("This video no longer exists.", 404);
    return p;
  }
  function touch(p: Project) {
    p.updatedAt = now();
    p.clips.sort((a, b) => a.order - b.order);
    return clone(p);
  }

  function buildEdl(p: Project): Edl {
    const segments: Segment[] = [];
    for (const clip of p.clips.filter((c) => c.status === "uploaded")) {
      const dur = clip.duration ?? 6;
      for (let t = 0; t + 0.6 < dur && segments.length < 14; t += 1.7) {
        segments.push({
          id: uid(),
          clipId: clip.id,
          in: Math.round(t * 100) / 100,
          out: Math.round(Math.min(dur, t + 1.6) * 100) / 100,
          zoom: { from: 1, to: segments.length % 3 === 2 ? 1.25 : 1.08, x: 0.5, y: 0.45 },
          sfx: segments.length === 0 ? null : segments.length % 3 === 2 ? "pop" : "whoosh",
        });
      }
    }
    let t = 0;
    const captions: Caption[] = SAMPLE_WORDS.map((ws, i) => {
      const start = t;
      const words = ws.map((w, j) => ({
        text: w,
        start: Math.round((start + j * 0.3) * 100) / 100,
        end: Math.round((start + j * 0.3 + 0.3) * 100) / 100,
        emphasis: w === w.toUpperCase() && w.length > 1,
      }));
      t = start + ws.length * 0.3 + 0.2;
      return { start, end: Math.round(t * 100) / 100, position: i === 0 ? "upper" : "lower", words };
    });
    return {
      version: 1, width: 1080, height: 1920, fps: 30, segments, captions,
      audio: { originalGain: 1, voiceoverGain: 1, sfxGain: 0.7 },
    };
  }

  /** Walks a project through the processing stages, like the real pipeline. */
  async function process(id: string, stages: Project["stage"][], after: (p: Project) => void) {
    const p = get(id);
    p.status = "processing";
    p.error = null;
    for (const stage of stages) {
      p.stage = stage;
      p.updatedAt = now();
      await wait(2500);
    }
    after(p);
    const first = p.clips.find((c) => c.url);
    p.render = {
      url: first?.url ?? "",
      downloadUrl: first?.url ?? "",
      posterUrl: "",
      duration: p.edl ? p.edl.segments.reduce((s, g) => s + g.out - g.in, 0) : 0,
      renderedAt: now(),
    };
    p.status = "ready";
    p.stage = null;
    p.updatedAt = now();
  }

  return {
    async listProjects() {
      await wait(250);
      return [...projects.values()].sort((a, b) => b.createdAt.localeCompare(a.createdAt)).map(clone);
    },
    async createProject(title) {
      await wait(200);
      const p: Project = {
        id: uid(), title, status: "draft", stage: null, error: null,
        createdAt: now(), updatedAt: now(), clips: [], edl: null, render: null, voiceover: null,
      };
      projects.set(p.id, p);
      return clone(p);
    },
    async getProject(id) {
      await wait(120);
      return clone(get(id));
    },
    async renameProject(id, title) {
      const p = get(id);
      p.title = title;
      return touch(p);
    },
    async deleteProject(id) {
      projects.delete(id);
    },
    async addClip(id, file) {
      const p = get(id);
      const clip: Clip = {
        id: uid(), filename: file.name, order: p.clips.length, status: "pending", duration: null, url: null,
      };
      p.clips.push(clip);
      return { clip: clone(clip), uploadUrl: `mock://${id}/${clip.id}` };
    },
    async upload(url, file, _type, onProgress) {
      for (let i = 1; i <= 10; i++) {
        await wait(120);
        onProgress(i / 10);
      }
      blobs.set(url, URL.createObjectURL(file));
    },
    async completeClip(id, clipId) {
      const p = get(id);
      const clip = p.clips.find((c) => c.id === clipId);
      if (!clip) throw new ApiError("That clip is gone.", 404);
      clip.status = "uploaded";
      clip.url = blobs.get(`mock://${id}/${clipId}`) ?? null;
      clip.duration = 5 + Math.round(Math.random() * 6);
      return touch(p);
    },
    async reorderClips(id, clipIds) {
      const p = get(id);
      clipIds.forEach((cid, i) => {
        const c = p.clips.find((x) => x.id === cid);
        if (c) c.order = i;
      });
      return touch(p);
    },
    async deleteClip(id, clipId) {
      const p = get(id);
      p.clips = p.clips.filter((c) => c.id !== clipId);
      p.clips.forEach((c, i) => (c.order = i));
      return touch(p);
    },
    async generate(id) {
      const p = get(id);
      if (!p.clips.some((c) => c.status === "uploaded")) throw new ApiError("Add at least one clip first.", 400);
      void process(id, ["transcribing", "planning", "rendering"], (q) => (q.edl = buildEdl(q)));
      await wait(50);
      return clone(get(id));
    },
    async saveEdl(id, edl) {
      const p = get(id);
      p.edl = clone(edl);
      return touch(p);
    },
    async render(id) {
      void process(id, ["rendering"], () => {});
      await wait(50);
      return clone(get(id));
    },
    async startVoiceover(id) {
      return { uploadUrl: `mock://${id}/voiceover` };
    },
    async completeVoiceover(id) {
      const url = blobs.get(`mock://${id}/voiceover`) ?? "";
      void process(id, ["voiceover", "rendering"], (q) => (q.voiceover = { url }));
      await wait(50);
      return clone(get(id));
    },
    async deleteVoiceover(id) {
      void process(id, ["rendering"], (q) => (q.voiceover = null));
      await wait(50);
      return clone(get(id));
    },
  };
}
