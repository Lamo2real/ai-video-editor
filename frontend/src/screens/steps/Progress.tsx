import { useState } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { computerHelp, kindOf, stageLabel, stagesFor, type RunKind } from "../../lib/stages";
import { hasHelper } from "../../lib/resolve";

type Props = Pick<StepProps, "project" | "setProject" | "resolve" | "goTo"> & {
  kind?: RunKind;
  /** One line with a bar, for inside the conversation. */
  compact?: boolean;
};

export function Progress({ project, setProject, resolve, goTo, kind, compact }: Props) {
  const { api } = useServices();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = kind ?? kindOf(project.stage, Boolean(project.render));
  const stages = stagesFor(project.stage, run);
  const now = project.stage ?? stages[0];
  const current = stages.indexOf(now);
  const label = stageLabel(now, run);
  const percent = typeof project.progress === "number" ? Math.round(Math.min(100, Math.max(0, project.progress))) : null;
  const connection = resolve.connection;
  const help = computerHelp(project.stage, connection);

  async function cancel() {
    setBusy(true);
    setError(null);
    try {
      setProject(await api.cancel(project.id));
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  const bar = percent !== null && (
    <span className="stage-progress">
      <span className="progress" role="progressbar" aria-label={label} aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <span style={{ transform: `scaleX(${percent / 100})` }} />
      </span>
      <span className="muted small tabular" aria-hidden>{percent}%</span>
    </span>
  );
  const blocked = help && (
    <div className="wait-help" role="status">
      <Icon name="alert" />
      <div>
        <p>{help}</p>
        {connection?.status === "not_connected" && (
          <button type="button" className="link" onClick={() => goTo("davinci")}>Connect DaVinci Resolve</button>
        )}
      </div>
    </div>
  );

  if (compact) {
    return (
      <div className="run">
        <div className="run-line">
          <span className="spinner" aria-hidden />
          <span className="stage-text">
            <span role="status">{label}</span>
            {bar}
          </span>
          <Button variant="ghost" busy={busy} onClick={cancel}>Cancel</Button>
        </div>
        {blocked}
        {error && <Notice>{error}</Notice>}
      </div>
    );
  }

  return (
    <div className="progress-panel glass">
      <div className="orb-stage" aria-hidden>
        <div className="orb-frame" />
        <div className="orb" />
      </div>
      {/* Only the stage is read out. The numbers change too often for that. */}
      <span className="sr-only" role="status">{label}</span>
      <ol className="stage-list">
        {stages.map((s, i) => {
          const state = i < current ? "done" : i === current ? "now" : "todo";
          return (
            <li key={s} className={`stage stage-${state}`} aria-current={state === "now" ? "step" : undefined}>
              <span className="stage-mark">{state === "done" ? <Icon name="check" size={16} /> : state === "now" ? <span className="spinner" /> : null}</span>
              <span className="stage-text">
                {stageLabel(s, run)}
                {state === "now" && bar}
              </span>
            </li>
          );
        })}
      </ol>
      {blocked}
      {error && <Notice>{error}</Notice>}
      <p className="muted">
        This usually takes a few minutes. {hasHelper() ? "Keep this app open" : "You can close this page, but keep the computer with DaVinci Resolve on"} until it is done.
      </p>
      <Button variant="ghost" icon="close" busy={busy} onClick={cancel}>Cancel</Button>
    </div>
  );
}
