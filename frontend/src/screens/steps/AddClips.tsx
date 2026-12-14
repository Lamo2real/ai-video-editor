import { useRef, useState, type DragEvent } from "react";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, IconButton, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { moveItem } from "../../lib/edl";

type Uploading = { key: string; name: string; progress: number; error?: string };

const MAX_PARALLEL = 2;

/** Length of a video file in seconds, read by the browser (undefined if it cannot tell). */
function videoDuration(file: File): Promise<number | undefined> {
  return new Promise((resolve) => {
    const v = document.createElement("video");
    const url = URL.createObjectURL(file);
    const done = (d?: number) => {
      URL.revokeObjectURL(url);
      resolve(d && Number.isFinite(d) ? d : undefined);
    };
    v.preload = "metadata";
    v.onloadedmetadata = () => done(v.duration);
    v.onerror = () => done();
    setTimeout(() => done(), 5000);
    v.src = url;
  });
}

export function AddClips({ project, setProject, goTo }: StepProps) {
  const { api } = useServices();
  const input = useRef<HTMLInputElement>(null);
  const [uploads, setUploads] = useState<Uploading[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [dropping, setDropping] = useState(false);
  const [dragId, setDragId] = useState<string | null>(null);
  const locked = project.status === "processing";

  const patch = (key: string, u: Partial<Uploading>) =>
    setUploads((list) => list.map((x) => (x.key === key ? { ...x, ...u } : x)));

  async function uploadOne(file: File, key: string) {
    try {
      const { clip, uploadUrl } = await api.addClip(project.id, file);
      await api.upload(uploadUrl, file, file.type || "video/mp4", (f) => patch(key, { progress: f }));
      setProject(await api.completeClip(project.id, clip.id, await videoDuration(file)));
      setUploads((list) => list.filter((x) => x.key !== key));
    } catch (e) {
      patch(key, { error: errorMessage(e) });
    }
  }

  async function addFiles(files: FileList | File[]) {
    setError(null);
    const videos = [...files].filter((f) => f.type.startsWith("video/") || /\.(mov|mp4|m4v|webm)$/i.test(f.name));
    if (videos.length < files.length) setError("Only video files can be added. The other files were skipped.");
    // Keep the order the person picked: phones name files by time, so sort by name.
    videos.sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    const queued = videos.map((f) => ({ file: f, key: `${f.name}-${f.size}-${Math.random()}` }));
    setUploads((list) => [...list, ...queued.map((q) => ({ key: q.key, name: q.file.name, progress: 0 }))]);
    const queue = queued.slice();
    // Uploads run a couple at a time, but are registered with the server in order.
    await Promise.all(
      Array.from({ length: MAX_PARALLEL }, async () => {
        for (let q = queue.shift(); q; q = queue.shift()) await uploadOne(q.file, q.key);
      }),
    );
  }

  async function reorder(ids: string[]) {
    try {
      setProject(await api.reorderClips(project.id, ids));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function remove(clipId: string) {
    try {
      setProject(await api.deleteClip(project.id, clipId));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const clips = project.clips;
  const ids = clips.map((c) => c.id);
  const uploading = uploads.some((u) => !u.error);
  const canContinue = clips.some((c) => c.status === "uploaded") && !uploading;

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDropping(false);
    if (!locked && e.dataTransfer.files.length) void addFiles(e.dataTransfer.files);
  }

  return (
    <div className="step-panel">
      <div className="step-intro">
        <h2>Add your clips</h2>
        <p>Add every clip for this video, in the order you filmed them. You can change the order after.</p>
      </div>

      {error && <Notice>{error}</Notice>}
      {locked && <Notice tone="info">Your video is being made. You can change clips when it is done.</Notice>}

      <div
        className={`dropzone ${dropping ? "is-over" : ""}`}
        onDragOver={(e) => {
          if (e.dataTransfer.types.includes("Files")) {
            e.preventDefault();
            setDropping(true);
          }
        }}
        onDragLeave={() => setDropping(false)}
        onDrop={onDrop}
      >
        <Icon name="upload" size={28} />
        <p><strong>Drop video clips here</strong></p>
        <p className="muted">or</p>
        <Button variant="secondary" size="lg" disabled={locked} onClick={() => input.current?.click()}>
          Choose clips
        </Button>
        <input
          ref={input}
          type="file"
          accept="video/*"
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files) void addFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </div>

      {(clips.length > 0 || uploads.length > 0) && (
        <ol className="clip-list" aria-label="Clips in order">
          {clips.map((c, i) => (
            <li
              key={c.id}
              className={`clip-row ${dragId === c.id ? "is-dragging" : ""}`}
              draggable={!locked}
              onDragStart={() => setDragId(c.id)}
              onDragEnd={() => setDragId(null)}
              onDragOver={(e) => {
                if (dragId && dragId !== c.id) e.preventDefault();
              }}
              onDrop={(e) => {
                e.preventDefault();
                if (!dragId || dragId === c.id) return;
                const from = ids.indexOf(dragId);
                void reorder(moveItem(ids, from, i - from));
                setDragId(null);
              }}
            >
              <span className="clip-grip" aria-hidden><Icon name="grip" /></span>
              <span className="clip-num">{i + 1}</span>
              <span className="clip-name" title={c.filename}>{c.filename}</span>
              <span className="clip-state muted">
                {c.status === "uploaded" ? (c.duration ? `${Math.round(c.duration)} s` : "Added") : "Waiting"}
              </span>
              <span className="row-actions">
                <IconButton icon="up" label={`Move ${c.filename} up`} disabled={locked || i === 0} onClick={() => reorder(moveItem(ids, i, -1))} />
                <IconButton icon="down" label={`Move ${c.filename} down`} disabled={locked || i === clips.length - 1} onClick={() => reorder(moveItem(ids, i, 1))} />
                <IconButton icon="trash" label={`Remove ${c.filename}`} disabled={locked} onClick={() => remove(c.id)} />
              </span>
            </li>
          ))}
          {uploads.map((u) => (
            <li key={u.key} className="clip-row is-uploading">
              <span className="clip-grip" aria-hidden />
              <span className="clip-num" aria-hidden />
              <span className="clip-name" title={u.name}>{u.name}</span>
              {u.error ? (
                <span className="clip-error">{u.error}</span>
              ) : (
                <span className="progress" role="progressbar" aria-label={`Uploading ${u.name}`} aria-valuenow={Math.round(u.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
                  <span style={{ transform: `scaleX(${u.progress})` }} />
                </span>
              )}
              <span className="row-actions">
                {u.error && <IconButton icon="close" label="Dismiss" onClick={() => setUploads((l) => l.filter((x) => x.key !== u.key))} />}
              </span>
            </li>
          ))}
        </ol>
      )}

      <div className="step-actions">
        <Button variant="primary" size="lg" disabled={!canContinue} onClick={() => goTo(2)}>
          {uploading ? "Uploading your clips" : "Next: make my video"}
        </Button>
      </div>
    </div>
  );
}
