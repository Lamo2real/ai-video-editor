import { useState } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, Notice } from "../../components/ui";
import { ModelChoice } from "../../components/ModelPicker";
import { useActingAs } from "../../lib/actingAs";
import { resolveNote, resolveStatus } from "../../lib/resolve";
import { Progress } from "./Progress";

export function MakeVideo(props: StepProps) {
  const { project, setProject, goTo, linked } = props;
  const { api } = useServices();
  const acting = useActingAs();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const clipCount = project.clips.filter((c) => c.status === "uploaded").length;

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      setProject(await api.generate(project.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  if (project.status === "processing") {
    return (
      <div className="step-panel">
        <div className="step-intro">
          <h2>Making your video</h2>
          <p>The AI goes through your {clipCount} {clipCount === 1 ? "clip" : "clips"}, then DaVinci Resolve edits the video.</p>
        </div>
        <Progress {...props} kind="make" />
      </div>
    );
  }

  const setup = !acting && (
    <div className="make-setup">
      <ModelChoice />
      <ResolveLine {...props} />
    </div>
  );

  if (project.render && project.status === "ready") {
    return (
      <div className="step-panel">
        <div className="step-intro">
          <h2>Your video is ready</h2>
          <p>Have a look and change anything you like. Starting over makes a new edit from your clips.</p>
        </div>
        {error && <Notice>{error}</Notice>}
        {setup}
        <div className="step-actions">
          <Button variant="primary" size="lg" onClick={() => goTo("review")}>Watch my video</Button>
          <Button variant="ghost" icon="redo" busy={busy} disabled={!linked} onClick={generate}>Start over with new choices</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="step-panel">
      <div className="step-intro">
        <h2>Make my video</h2>
        <p>
          The AI listens to your clips and keeps the moments that matter. DaVinci Resolve then cuts them into a short
          video on your computer, with zooms, sounds and captions.
        </p>
      </div>
      {project.status === "failed" && (
        <Notice>{project.error ?? "Something went wrong while making your video."} Try again, or change your clips.</Notice>
      )}
      {error && <Notice>{error}</Notice>}
      <ul className="facts">
        <li><span><strong>{clipCount}</strong> {clipCount === 1 ? "clip" : "clips"} added</span></li>
        <li>Every shot is 2 seconds or less</li>
        <li>Vertical, ready for Shorts, Reels and TikTok</li>
      </ul>
      {setup}
      <div className="step-actions">
        <Button variant="primary" size="lg" icon="cut" busy={busy} disabled={!linked} onClick={generate}>
          {project.status === "failed" ? "Try again" : "Make my video"}
        </Button>
        <Button variant="ghost" onClick={() => goTo("clips")}>Change clips</Button>
      </div>
    </div>
  );
}

/** One line: is DaVinci Resolve there to do the work? */
function ResolveLine({ resolve, goTo }: StepProps) {
  const c = resolve.connection;
  if (!c) return null;
  const waits = c.status === "offline" || c.status === "needs_attention";
  return (
    <div className="resolve-line">
      <span className={`conn-status conn-${c.status}`} role="status">
        <span>DaVinci Resolve: {c.status === "not_connected" ? "not connected" : resolveStatus(c).replace(/^Connected/, "connected")}</span>
      </span>
      {waits && <span className="conn-note is-warn">{resolveNote(c)}</span>}
      {c.status !== "connected" && (
        <button type="button" className="link" onClick={() => goTo("davinci")}>
          {waits ? "See the connection" : "Connect DaVinci Resolve"}
        </button>
      )}
    </div>
  );
}
