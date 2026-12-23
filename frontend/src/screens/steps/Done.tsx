import { useState } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { go } from "../../router";
import { Button, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { Player, useRenderUrl } from "./Review";

function fileName(title: string) {
  return `${title.replace(/[^\w\- ]+/g, "").trim().replace(/\s+/g, "-").toLowerCase() || "video"}.mp4`;
}

export function Done({ project, goTo }: StepProps) {
  const { api } = useServices();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const url = useRenderUrl(project);

  async function newVideo() {
    setBusy(true);
    try {
      const p = await api.createProject(`Video from ${new Date().toLocaleDateString(undefined, { day: "numeric", month: "short" })}`);
      go({ name: "project", id: p.id });
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div className="review">
      <div className="review-player">
        <Player src={url} />
      </div>
      <div className="review-editor">
        <div className="step-intro">
          <span className="done-mark" aria-hidden><Icon name="check" size={22} /></span>
          <h2>Your video is finished</h2>
          <p>Post it to your accounts, or save it to your device. You can come back and change it any time.</p>
        </div>
        {error && <Notice>{error}</Notice>}
        <div className="step-actions">
          <Button variant="primary" size="lg" icon="send" disabled={!url} onClick={() => goTo("publish")}>
            Post to my accounts
          </Button>
          <a className={`btn btn-secondary btn-lg ${url ? "" : "is-disabled"}`} href={project.render?.downloadUrl || url || undefined} download={fileName(project.title)} aria-disabled={!url}>
            <Icon name="download" /> <span>Download video</span>
          </a>
          <Button variant="ghost" icon="plus" busy={busy} onClick={newVideo}>Make another video</Button>
        </div>
      </div>
    </div>
  );
}
