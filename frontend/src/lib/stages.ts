import type { ProjectStage, ResolveConnection } from "../api/types";

export type Stage = Exclude<ProjectStage, null>;
/** What started the work: a new video, a prompt, a hand edit or a voiceover. */
export type RunKind = "make" | "prompt" | "render" | "voiceover";

export const STAGE_LABEL: Record<Stage, string> = {
  transcribing: "Listening to what you say",
  planning: "Picking the best moments",
  voiceover: "Cleaning up your voice",
  waiting: "Waiting for DaVinci Resolve",
  building: "Editing in DaVinci Resolve",
  rendering: "Making the video file",
  uploading: "Bringing the video back",
  checking: "Checking the result",
};

export const stageLabel = (stage: Stage, kind: RunKind) =>
  stage === "planning" && kind === "prompt" ? "Planning your change" : STAGE_LABEL[stage];

const TAIL: Stage[] = ["waiting", "building", "rendering", "uploading", "checking"];
const LEAD: Record<RunKind, Stage[]> = {
  make: ["transcribing", "planning"],
  prompt: ["planning"],
  render: [],
  voiceover: ["voiceover"],
};

/** Guesses what is running after a reload, when only the stage is known. */
export function kindOf(stage: ProjectStage, hasRender: boolean): RunKind {
  if (stage === "voiceover") return "voiceover";
  if (!hasRender || stage === "transcribing") return "make";
  return stage === "planning" ? "prompt" : "render";
}

/** The steps to show, in order. A stage outside the usual path is still shown, first. */
export function stagesFor(stage: ProjectStage, kind: RunKind): Stage[] {
  const list = [...LEAD[kind], ...TAIL];
  return stage && !list.includes(stage) ? [stage, ...list] : list;
}

/** What the person has to do before their computer can go on, or null when nothing is in the way. */
export function computerHelp(stage: ProjectStage, c: ResolveConnection | null): string | null {
  if (!c || !stage || !TAIL.includes(stage) || stage === "checking") return null;
  const machine = c.machine ?? "Your computer";
  if (c.status === "offline")
    return `${machine} is offline. Turn it on and open the Cutline desktop app there. Your video goes on by itself.`;
  if (stage !== "waiting") return null;
  if (c.status === "not_connected") return "DaVinci Resolve is no longer connected. Connect it again to go on.";
  if (c.status === "needs_attention") return c.problem ?? `Open DaVinci Resolve Studio on ${c.machine ?? "your computer"}.`;
  return null;
}
