import { useState } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, Notice } from "../../components/ui";
import { Progress } from "./Progress";

export function MakeVideo({ project, setProject, goTo }: StepProps) {
  const { api } = useServices();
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
          <p>Cutline is going through your {clipCount} {clipCount === 1 ? "clip" : "clips"}.</p>
        </div>
        <Progress project={project} />
      </div>
    );
  }

  if (project.render && project.status === "ready") {
    return (
      <div className="step-panel">
        <div className="step-intro">
          <h2>Your video is ready</h2>
          <p>Have a look and change anything you like.</p>
        </div>
        <div className="step-actions">
          <Button variant="primary" size="lg" onClick={() => goTo(3)}>Watch my video</Button>
          <Button variant="ghost" icon="redo" busy={busy} onClick={generate}>Start over with new choices</Button>
        </div>
      </div>
    );
  }

  return (
    <div className="step-panel">
      <div className="step-intro">
        <h2>Make my video</h2>
        <p>Cutline listens to your clips, keeps the moments that matter, and cuts them into a short video with zooms, sounds and captions.</p>
      </div>
      {project.status === "failed" && (
        <Notice>{project.error ?? "Something went wrong while making your video."} Try again, or change your clips.</Notice>
      )}
      {error && <Notice>{error}</Notice>}
      <ul className="facts">
        <li><strong>{clipCount}</strong> {clipCount === 1 ? "clip" : "clips"} added</li>
        <li>Every shot is 2 seconds or less</li>
        <li>Vertical, ready for Shorts, Reels and TikTok</li>
      </ul>
      <div className="step-actions">
        <Button variant="primary" size="lg" icon="cut" busy={busy} onClick={generate}>
          {project.status === "failed" ? "Try again" : "Make my video"}
        </Button>
        <Button variant="ghost" onClick={() => goTo(1)}>Change clips</Button>
      </div>
    </div>
  );
}
