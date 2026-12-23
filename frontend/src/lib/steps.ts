import type { Project, ResolveConnection } from "../api/types";

export type StepId = "clips" | "davinci" | "make" | "review" | "voiceover" | "done" | "publish";

export const STEPS: { id: StepId; label: string }[] = [
  { id: "clips", label: "Add clips" },
  { id: "davinci", label: "DaVinci" },
  { id: "make", label: "Make video" },
  { id: "review", label: "Check it" },
  { id: "voiceover", label: "Voiceover" },
  { id: "done", label: "Done" },
  { id: "publish", label: "Post it" },
];

type Flow = Pick<Project, "clips" | "render" | "status" | "stage" | "publications">;

/** A computer is paired. It may be asleep or need attention: work then waits in the queue. */
export const isLinked = (c: ResolveConnection | null) => c !== null && c.status !== "not_connected";

const hasClips = (p: Flow) => p.clips.some((c) => c.status === "uploaded");

/** Where to open a video. */
export function firstStep(p: Flow, linked: boolean): StepId {
  if (!hasClips(p)) return "clips";
  if (p.status === "processing") return p.stage === "voiceover" ? "voiceover" : p.render ? "review" : "make";
  if (!p.render) return linked ? "make" : "davinci";
  return p.publications?.length ? "publish" : "review";
}

export function reachable(step: StepId, p: Flow, linked: boolean): boolean {
  switch (step) {
    case "clips":
    case "davinci":
      return true;
    case "make":
      return hasClips(p) && (linked || p.status === "processing");
    case "review":
      return Boolean(p.render);
    default:
      return Boolean(p.render) && p.status !== "processing";
  }
}

/** Where a request to go somewhere really lands: Make video needs DaVinci Resolve first. */
export const landing = (step: StepId, linked: boolean): StepId => (step === "make" && !linked ? "davinci" : step);

export function stepState(step: StepId, current: StepId, linked: boolean): "current" | "done" | "todo" {
  if (step === current) return "current";
  if (step === "davinci") return linked ? "done" : "todo";
  const at = (s: StepId) => STEPS.findIndex((x) => x.id === s);
  return at(step) < at(current) ? "done" : "todo";
}
