import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { StepProps } from "../ProjectFlow";
import { useServices, errorMessage } from "../../services";
import { Button, IconButton, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { moveItem } from "../../lib/edl";
import { AiBrief } from "./AiBrief";
import {
  fileSourceName,
  isVideoFile,
  useWindowFileDrop,
  type DragInfo,
} from "../../lib/fileDrag";

type Uploading = {
  key: string;
  name: string;
  progress: number;
  error?: string;
};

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
  const [dragId, setDragId] = useState<string | null>(null);
  const locked = project.status === "processing";

  const patch = (key: string, u: Partial<Uploading>) =>
    setUploads((list) => list.map((x) => (x.key === key ? { ...x, ...u } : x)));

  async function uploadOne(file: File, key: string) {
    try {
      const { clip, uploadUrl } = await api.addClip(project.id, file);
      await api.upload(uploadUrl, file, file.type || "video/mp4", (f) =>
        patch(key, { progress: f }),
      );
      setProject(
        await api.completeClip(project.id, clip.id, await videoDuration(file)),
      );
      setUploads((list) => list.filter((x) => x.key !== key));
    } catch (e) {
      patch(key, { error: errorMessage(e) });
    }
  }

  async function addFiles(files: FileList | File[]) {
    setError(null);
    const videos = [...files].filter(isVideoFile);
    if (!videos.length)
      return setError("Only video files can be added, like MOV or MP4.");
    if (videos.length < files.length)
      setError("Only video files can be added. The other files were skipped.");
    // Keep the order the person picked: phones name files by time, so sort by name.
    videos.sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { numeric: true }),
    );
    const queued = videos.map((f) => ({
      file: f,
      key: `${f.name}-${f.size}-${Math.random()}`,
    }));
    setUploads((list) => [
      ...list,
      ...queued.map((q) => ({ key: q.key, name: q.file.name, progress: 0 })),
    ]);
    const queue = queued.slice();
    // Uploads run a couple at a time, but are registered with the server in order.
    await Promise.all(
      Array.from({ length: MAX_PARALLEL }, async () => {
        for (let q = queue.shift(); q; q = queue.shift())
          await uploadOne(q.file, q.key);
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

  // While this step is open the whole window takes clips: drop them anywhere.
  const drag = useWindowFileDrop(
    locked ? null : (files) => void addFiles(files),
  );
  const source = fileSourceName();

  return (
    <div className="step-panel">
      <div className="step-intro">
        <h2>Add your clips</h2>
        <p>
          Add every clip for this video, in the order you filmed them. You can
          change the order after.
        </p>
      </div>

      {error && <Notice>{error}</Notice>}
      {locked && (
        <Notice tone="info">
          Your video is being made. You can change clips when it is done.
        </Notice>
      )}

      <div
        className={`dropzone ${drag ? "is-over" : ""} ${clips.length ? "is-compact" : ""}`}
      >
        <ClipStack />
        <div className="dropzone-text">
          <p className="dropzone-title">
            <span className="on-pointer">
              {clips.length ? "Drag more clips here" : "Drag your clips here"}
            </span>
            <span className="on-touch">
              {clips.length ? "Add more clips" : "Add clips from your phone"}
            </span>
          </p>
          <p className="muted on-pointer">
            {source
              ? `Straight from ${source}, a folder or your desktop. `
              : ""}
            Drop them anywhere on this page.
          </p>
          <p className="muted small">
            MOV or MP4, as many as you like. They go in the order they were
            filmed.
          </p>
        </div>
        <Button
          variant="secondary"
          size="lg"
          icon="upload"
          disabled={locked}
          onClick={() => input.current?.click()}
        >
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

      {drag && createPortal(<DropOverlay drag={drag} />, document.body)}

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
              <span className="clip-grip" aria-hidden>
                <Icon name="grip" />
              </span>
              <span className="clip-num">{i + 1}</span>
              <span className="clip-name" title={c.filename}>
                {c.filename}
              </span>
              <span className="clip-state muted">
                {c.status === "uploaded"
                  ? c.duration
                    ? `${Math.round(c.duration)} s`
                    : "Added"
                  : "Waiting"}
              </span>
              <span className="row-actions">
                <IconButton
                  icon="up"
                  label={`Move ${c.filename} up`}
                  disabled={locked || i === 0}
                  onClick={() => reorder(moveItem(ids, i, -1))}
                />
                <IconButton
                  icon="down"
                  label={`Move ${c.filename} down`}
                  disabled={locked || i === clips.length - 1}
                  onClick={() => reorder(moveItem(ids, i, 1))}
                />
                <IconButton
                  icon="trash"
                  label={`Remove ${c.filename}`}
                  disabled={locked}
                  onClick={() => remove(c.id)}
                />
              </span>
            </li>
          ))}
          {uploads.map((u) => (
            <li key={u.key} className="clip-row is-uploading">
              <span className="clip-grip" aria-hidden />
              <span className="clip-num" aria-hidden />
              <span className="clip-name" title={u.name}>
                {u.name}
              </span>
              {u.error ? (
                <span className="clip-error">{u.error}</span>
              ) : (
                <span
                  className="progress"
                  role="progressbar"
                  aria-label={`Uploading ${u.name}`}
                  aria-valuenow={Math.round(u.progress * 100)}
                  aria-valuemin={0}
                  aria-valuemax={100}
                >
                  <span style={{ transform: `scaleX(${u.progress})` }} />
                </span>
              )}
              <span className="row-actions">
                {u.error && (
                  <IconButton
                    icon="close"
                    label="Dismiss"
                    onClick={() =>
                      setUploads((l) => l.filter((x) => x.key !== u.key))
                    }
                  />
                )}
              </span>
            </li>
          ))}
        </ol>
      )}

      <AiBrief
        project={project}
        setProject={setProject}
        locked={locked}
        videoDuration={videoDuration}
      />

      <div className="step-actions">
        <Button
          variant="primary"
          size="lg"
          disabled={!canContinue}
          onClick={() => goTo("make")}
        >
          {uploading ? "Uploading your clips" : "Next: make my video"}
        </Button>
      </div>
    </div>
  );
}

/** Three clip cards, slightly fanned: what the drop area takes. They spread when files hover. */
function ClipStack() {
  return (
    <span className="clip-stack" aria-hidden>
      <span className="clip-card c1" />
      <span className="clip-card c2" />
      <span className="clip-card c3">
        <Icon name="play" size={16} />
      </span>
    </span>
  );
}

/** Covers the window while files are dragged over it, so it is clear they can be let go anywhere. */
function DropOverlay({ drag }: { drag: DragInfo }) {
  const others = drag.count - drag.videos;
  const none = drag.count > 0 && drag.videos === 0;
  const title = none
    ? "These aren't video files"
    : drag.videos > 1
      ? `Drop to add ${drag.videos} clips`
      : "Drop to add your clip";
  const note = none
    ? "Only videos can be added, like MOV or MP4."
    : others > 0
      ? `${others} ${others === 1 ? "file isn't a video and will" : "files aren't videos and will"} be skipped.`
      : "Let go anywhere. They go in the order they were filmed.";
  return (
    <div
      className={`drop-overlay ${none ? "is-wrong" : ""}`}
      role="status"
      aria-live="polite"
    >
      <div className="drop-target">
        <ClipStack />
        <p className="drop-title">{title}</p>
        <p className="muted">{note}</p>
      </div>
    </div>
  );
}
