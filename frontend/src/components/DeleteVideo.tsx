import { useEffect, useRef, useState } from "react";
import type { Project } from "../api/types";
import { useServices, errorMessage } from "../services";
import { Button, Notice } from "./ui";

/** Asks once, then deletes the video with its clips. */
export function DeleteVideo({ project, onClose, onDeleted }: { project: Project; onClose: () => void; onDeleted: () => void }) {
  const { api } = useServices();
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    const d = ref.current;
    d?.showModal();
    return () => d?.close();
  }, []);

  async function remove() {
    setBusy(true);
    setProblem(null);
    try {
      await api.deleteProject(project.id);
      onDeleted();
    } catch (e) {
      setProblem(errorMessage(e));
      setBusy(false);
    }
  }

  const posted = project.publications?.some((x) => x.publishedAt);
  return (
    <dialog
      ref={ref}
      className="whats-new ask"
      aria-labelledby="delete-title"
      aria-describedby="delete-text"
      onCancel={(e) => (e.preventDefault(), !busy && onClose())}
    >
      <h2 id="delete-title">Delete "{project.title}"?</h2>
      <p id="delete-text" className="muted">
        {project.status === "processing" && "It is being made right now, and that stops. "}
        The video and its clips are deleted from Cutline. This can't be undone.
        {posted && " Posts that are already online stay there, but their numbers leave Stats."}
      </p>
      {problem && <Notice>{problem}</Notice>}
      <div className="ask-actions">
        <Button variant="ghost" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button variant="danger" icon="trash" onClick={remove} busy={busy}>Delete video</Button>
      </div>
    </dialog>
  );
}
