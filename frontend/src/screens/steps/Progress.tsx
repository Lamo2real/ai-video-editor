import type { Project, ProjectStage } from "../../api/types";
import { Icon } from "../../components/Icon";

const LABELS: Record<Exclude<ProjectStage, null>, string> = {
  transcribing: "Listening to what you say",
  planning: "Picking the best moments",
  rendering: "Putting your video together",
  voiceover: "Cleaning up your voice",
};

export function stagesFor(p: Project): Exclude<ProjectStage, null>[] {
  if (p.stage === "voiceover") return ["voiceover", "rendering"];
  if (p.stage === "rendering" && p.edl && p.render) return ["rendering"];
  return ["transcribing", "planning", "rendering"];
}

export function Progress({ project }: { project: Project }) {
  const stages = stagesFor(project);
  const current = project.stage ? stages.indexOf(project.stage) : 0;
  return (
    <div className="progress-panel glass" role="status" aria-live="polite">
      <div className="orb-stage" aria-hidden>
        <div className="orb-frame" />
        <div className="orb" />
      </div>
      <ol className="stage-list">
        {stages.map((s, i) => {
          const state = i < current ? "done" : i === current ? "now" : "todo";
          return (
            <li key={s} className={`stage stage-${state}`}>
              <span className="stage-mark">{state === "done" ? <Icon name="check" size={16} /> : state === "now" ? <span className="spinner" /> : null}</span>
              <span>{LABELS[s]}</span>
            </li>
          );
        })}
      </ol>
      <p className="muted">This usually takes a few minutes. You can close the app; Cutline keeps working.</p>
    </div>
  );
}
