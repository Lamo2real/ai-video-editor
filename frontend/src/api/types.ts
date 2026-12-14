// Mirrors docs/API.md. Change the contract first, then this file.

export type ProjectStatus = "draft" | "processing" | "ready" | "failed";
export type ProjectStage = "transcribing" | "planning" | "rendering" | "voiceover" | null;

export type Clip = {
  id: string;
  filename: string;
  order: number;
  status: "pending" | "uploaded";
  duration: number | null;
  url: string | null;
};

export type SfxName = "whoosh" | "pop" | "riser";

export type Segment = {
  id: string;
  clipId: string;
  in: number;
  out: number;
  zoom: { from: number; to: number; x: number; y: number };
  sfx: SfxName | null;
};

export type CaptionWord = { text: string; start: number; end: number; emphasis: boolean };

export type Caption = {
  start: number;
  end: number;
  position: "upper" | "middle" | "lower";
  words: CaptionWord[];
};

export type Edl = {
  version: 1;
  width: 1080;
  height: 1920;
  fps: 30;
  segments: Segment[];
  captions: Caption[];
  audio: { originalGain: number; voiceoverGain: number; sfxGain: number };
};

export type Project = {
  id: string;
  title: string;
  status: ProjectStatus;
  stage: ProjectStage;
  error: string | null;
  createdAt: string;
  updatedAt: string;
  clips: Clip[];
  edl: Edl | null;
  render: { url: string; downloadUrl: string; posterUrl: string; duration: number; renderedAt: string } | null;
  voiceover: { url: string } | null;
};

export interface Api {
  listProjects(): Promise<Project[]>;
  createProject(title: string): Promise<Project>;
  getProject(id: string): Promise<Project>;
  renameProject(id: string, title: string): Promise<Project>;
  deleteProject(id: string): Promise<void>;
  addClip(id: string, file: File): Promise<{ clip: Clip; uploadUrl: string }>;
  completeClip(id: string, clipId: string, duration?: number): Promise<Project>;
  reorderClips(id: string, clipIds: string[]): Promise<Project>;
  deleteClip(id: string, clipId: string): Promise<Project>;
  generate(id: string): Promise<Project>;
  saveEdl(id: string, edl: Edl): Promise<Project>;
  render(id: string): Promise<Project>;
  startVoiceover(id: string, contentType: string): Promise<{ uploadUrl: string }>;
  completeVoiceover(id: string): Promise<Project>;
  deleteVoiceover(id: string): Promise<Project>;
  /** Uploads a file to a presigned URL. Mock mode keeps it in memory. */
  upload(url: string, file: Blob, contentType: string, onProgress: (fraction: number) => void): Promise<void>;
}
