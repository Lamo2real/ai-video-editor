// Mirrors docs/API.md and docs/RESOLVE.md. Change the contract first, then this file.

export type ProjectStatus = "draft" | "processing" | "ready" | "failed";
/** waiting: queued for the computer. checking: the AI looks at the finished video and may fix it once. */
export type ProjectStage =
  | "transcribing"
  | "planning"
  | "voiceover"
  | "waiting"
  | "building"
  | "rendering"
  | "uploading"
  | "checking"
  | null;

export type Clip = {
  id: string;
  filename: string;
  order: number;
  status: "pending" | "uploaded";
  duration: number | null;
  url: string | null;
};

export type SfxName = "whoosh" | "pop" | "riser";
export type Transition = "cut" | "whip" | "zoom" | "dip";

export type Segment = {
  id: string;
  clipId: string;
  in: number;
  out: number;
  zoom: { from: number; to: number; x: number; y: number };
  sfx: SfxName | null;
  /** 1 = normal; above 1 = timelapse (on screen for (out - in) / speed seconds). */
  speed?: number;
  /** How this shot joins the one before it. */
  transition?: Transition;
  /** Where the 9:16 window sits across wider footage: 0 left edge, 0.5 centre, 1 right edge. */
  cropX?: number;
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
  suggestedCaption?: string | null;
  publications?: Publication[];
  /** The AI model that made the edit; null when the simple built-in editor did. */
  planModel?: string | null;
  /** True once the person changed the AI's edit by hand. */
  userEdited?: boolean;
  /** What the video is and what the AI should look for. Empty when not given. */
  brief?: string;
  /** A video whose look the edit copies. */
  reference?: Reference | null;
  /** 0 to 100 within building, rendering or uploading. */
  progress?: number | null;
  /** Extra DaVinci Resolve steps the AI added. They run again on every rebuild. */
  ops?: Op[];
  /** The conversation with the AI about this video, newest last. */
  messages?: Message[];
  /** What Resolve could not do in the latest video, in plain words. */
  warnings?: string[];
};

export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };

export type Op =
  | { do: "item"; shot: string; call: string; args: Json[] }
  | { do: "graph"; shot: string; call: string; args: Json[] }
  | { do: "timeline"; call: string; args: Json[] }
  | { do: "project"; call: string; args: Json[] }
  | {
      do: "fusion";
      shot: string;
      tool: string;
      inputs?: Record<string, number | string | [number, number]>;
      keys?: Record<string, [number, number][]>;
    };

export type Message = { id: string; role: "user" | "assistant"; text: string; at: string; model: string | null };

export type ComputerOs = "mac" | "windows" | "linux";

export type ResolveConnection = {
  /** offline: no word from the computer. needs_attention: the computer is there, Resolve is not ready (see problem). */
  status: "not_connected" | "offline" | "needs_attention" | "connected";
  machine: string | null;
  os: ComputerOs | null;
  resolveVersion: string | null;
  problem: string | null;
  connectedAt: string | null;
  lastSeenAt: string | null;
};
export type PairCode = { code: string; expiresAt: string };

export type Reference = {
  filename: string;
  url: string;
  duration: number | null;
  /** Measured once the video is made: average shot length in seconds. */
  averageShot?: number | null;
};

// ---- Phase 2: publishing, stats, monetization -----------------------------------------------------

export type Platform = "youtube" | "instagram" | "facebook" | "tiktok";
export const PLATFORMS: Platform[] = ["youtube", "instagram", "facebook", "tiktok"];

export type Connection = {
  platform: Platform;
  status: "connected" | "not_connected" | "needs_setup";
  accountName: string | null;
  connectedAt: string | null;
  note: string | null;
};

export type Counts = { views: number; likes: number; comments: number; shares: number };

export type Publication = {
  platform: Platform;
  status: "queued" | "publishing" | "published" | "sent_to_drafts" | "failed";
  url: string | null;
  error: string | null;
  publishedAt: string | null;
  stats: Counts | null;
};

export type Monetization = {
  platform: Platform;
  program: string;
  status: "eligible" | "in_progress" | "invite_only" | "not_connected";
  requirements: { label: string; current: number | null; target: number; unit: string; met: boolean }[];
  estimate: string | null;
  note: string | null;
  sourceUrl: string;
  checkedAt: string;
};

export type StatsVideo = {
  projectId: string;
  title: string;
  posterUrl: string;
  publishedAt: string;
  totals: Counts;
  engagementRate: number;
  platforms: { platform: Platform; url: string | null; counts: Counts }[];
};

export type Stats = {
  updatedAt: string | null;
  periods: { thisMonth: Counts; thisYear: Counts; allTime: Counts };
  platforms: { platform: Platform; connected: boolean; followers: number | null; allTime: Counts }[];
  daily: { date: string; views: number }[];
  videos: StatsVideo[];
  monetization: Monetization[];
};

export type Insights = {
  text: string;
  updatedAt: string | null;
  /** Measured style of the best recent edits, in one sentence. */
  profileText?: string;
  /** Titles of the videos it learned from. */
  basedOn?: string[];
};

export type AiModel = { id: string; name: string; maker: string; note: string; available: boolean };
export type Models = { selected: string; default: string; fallback: string; models: AiModel[] };

export type Role = "owner" | "user";
export type Me = { email: string; role: Role };
export type AppUser = {
  email: string;
  name: string | null;
  role: Role;
  /** invited: the email went out and the link still works. expired: the link ran out (7 days). */
  status: "active" | "invited" | "expired" | "disabled";
  since: string | null;
  /** False for people added before invite emails existed: their first email has not gone out yet. */
  emailed: boolean;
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
  /** Asks the AI for a change in plain words. */
  prompt(id: string, text: string): Promise<Project>;
  cancel(id: string): Promise<Project>;
  startVoiceover(id: string, contentType: string): Promise<{ uploadUrl: string }>;
  completeVoiceover(id: string): Promise<Project>;
  deleteVoiceover(id: string): Promise<Project>;
  setBrief(id: string, brief: string): Promise<Project>;
  startReference(id: string, file: File): Promise<{ uploadUrl: string }>;
  completeReference(id: string, duration?: number): Promise<Project>;
  deleteReference(id: string): Promise<Project>;
  getResolve(): Promise<ResolveConnection>;
  pairResolve(): Promise<PairCode>;
  disconnectResolve(): Promise<ResolveConnection>;
  listConnections(): Promise<Connection[]>;
  startConnection(platform: Platform): Promise<{ authorizeUrl: string }>;
  disconnect(platform: Platform): Promise<Connection[]>;
  publish(id: string, platforms: Platform[], caption: string): Promise<Project>;
  getStats(): Promise<Stats>;
  getInsights(): Promise<Insights>;
  getModels(): Promise<Models>;
  selectModel(id: string): Promise<Models>;
  getMe(): Promise<Me>;
  listUsers(): Promise<AppUser[]>;
  addUser(email: string, name: string): Promise<AppUser>;
  renameUser(email: string, name: string): Promise<AppUser>;
  /** Emails the invite again with a fresh link. */
  resendInvite(email: string): Promise<AppUser>;
  setUserEnabled(email: string, enabled: boolean): Promise<AppUser>;
  removeUser(email: string): Promise<void>;
  /** Uploads a file to a presigned URL. Mock mode keeps it in memory. */
  upload(url: string, file: Blob, contentType: string, onProgress: (fraction: number) => void): Promise<void>;
}
