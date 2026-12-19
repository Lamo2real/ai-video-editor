import { useEffect, useRef, useState } from "react";
import type { Project } from "../../api/types";
import { useServices, errorMessage } from "../../services";
import { Button, IconButton } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { isVideoFile } from "../../lib/fileDrag";

export const MAX_BRIEF = 1500;
const SAVE_AFTER_MS = 700;

/** One tap fills the description with a good start the person can then change. */
export const IDEAS: { label: string; text: string }[] = [
  {
    label: "Football highlights",
    text: "Football highlights. Find the best moments: dribbles past defenders, skills, shots and goals. Keep the player with the ball in the middle of the screen and the ball always in view.",
  },
  {
    label: "Talking to camera",
    text: "Me talking to camera. Keep my best lines, cut the pauses and the mistakes, and keep my face in view.",
  },
  {
    label: "A product",
    text: "Showing a product. Open with the product, show it up close and in use, and keep it in view in every shot.",
  },
  {
    label: "A trip",
    text: "A trip. Open with the most beautiful view, then follow the day in order. Fast and full of energy.",
  },
  {
    label: "Cooking",
    text: "Cooking a recipe. Show every step in order, speed up the slow parts and end on the finished dish.",
  },
];

type SaveState = "idle" | "saving" | "saved" | "error";

type Props = {
  project: Project;
  setProject: (p: Project) => void;
  locked: boolean;
  videoDuration: (file: File) => Promise<number | undefined>;
};

export function AiBrief({ project, setProject, locked, videoDuration }: Props) {
  return (
    <section className="ai-help" aria-labelledby="ai-help-title">
      <div className="ai-help-head">
        <h3 id="ai-help-title">Tell the AI what you want</h3>
        <span className="optional">Optional</span>
      </div>
      <BriefBox project={project} setProject={setProject} locked={locked} />
      <ExampleVideo
        project={project}
        setProject={setProject}
        locked={locked}
        videoDuration={videoDuration}
      />
    </section>
  );
}

function BriefBox({ project, setProject, locked }: Omit<Props, "videoDuration">) {
  const { api } = useServices();
  const [text, setText] = useState(project.brief ?? "");
  const [state, setState] = useState<SaveState>("idle");
  const [error, setError] = useState<string | null>(null);
  const saved = useRef(project.brief ?? "");
  const timer = useRef<number | undefined>(undefined);
  const box = useRef<HTMLTextAreaElement>(null);

  async function save(value: string) {
    window.clearTimeout(timer.current);
    if (value.trim() === saved.current.trim()) return;
    setState("saving");
    try {
      const p = await api.setBrief(project.id, value);
      saved.current = p.brief ?? "";
      setProject(p);
      setState("saved");
      setError(null);
    } catch (e) {
      setState("error");
      setError(errorMessage(e));
    }
  }

  function change(value: string) {
    setText(value);
    setState("idle");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void save(value), SAVE_AFTER_MS);
  }

  useEffect(() => () => window.clearTimeout(timer.current), []);

  function addIdea(idea: string) {
    const next = text.trim() ? `${text.trim()}\n${idea}` : idea;
    setText(next);
    void save(next);
    box.current?.focus();
  }

  const left = MAX_BRIEF - text.length;
  const status =
    state === "saving"
      ? "Saving"
      : state === "saved"
        ? "Saved"
        : state === "error"
          ? error
          : "The AI follows this first when it makes your video.";

  return (
    <div className="brief">
      <label htmlFor="brief" className="brief-label">
        What is this video, and what should the AI look for?
      </label>
      <textarea
        id="brief"
        ref={box}
        className="brief-box"
        rows={3}
        maxLength={MAX_BRIEF}
        value={text}
        disabled={locked}
        placeholder="For example: a football match. Find the best dribbles past defenders, the shots and the goals. Keep the player with the ball in the middle and the ball always in view."
        onChange={(e) => change(e.target.value)}
        onBlur={() => void save(text)}
      />
      <div className="brief-ideas" role="group" aria-label="Start from an idea">
        {IDEAS.map((idea) => (
          <button
            key={idea.label}
            type="button"
            className="idea"
            disabled={locked}
            onClick={() => addIdea(idea.text)}
          >
            <Icon name="plus" size={14} />
            {idea.label}
          </button>
        ))}
      </div>
      <div className="brief-foot">
        <span
          className={`small ${state === "error" ? "brief-error" : "muted"}`}
          role="status"
          aria-live="polite"
        >
          {state === "saved" && <Icon name="check" size={14} />}
          {status}
        </span>
        {left < 200 && (
          <span className="muted small tabular">{left} characters left</span>
        )}
      </div>
    </div>
  );
}

function ExampleVideo({ project, setProject, locked, videoDuration }: Props) {
  const { api } = useServices();
  const input = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const ref = project.reference;

  async function add(file: File) {
    setError(null);
    if (!isVideoFile(file))
      return setError("The example has to be a video, like MOV or MP4.");
    setName(file.name);
    setProgress(0);
    try {
      const { uploadUrl } = await api.startReference(project.id, file);
      await api.upload(uploadUrl, file, file.type || "video/mp4", setProgress);
      setProject(await api.completeReference(project.id, await videoDuration(file)));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setProgress(null);
    }
  }

  async function remove() {
    setError(null);
    try {
      setProject(await api.deleteReference(project.id));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  const picker = (
    <input
      ref={input}
      type="file"
      accept="video/*"
      hidden
      onChange={(e) => {
        const f = e.target.files?.[0];
        if (f) void add(f);
        e.target.value = "";
      }}
    />
  );

  if (progress !== null) {
    return (
      <div className="example is-busy">
        <span className="example-thumb" aria-hidden>
          <Icon name="film" />
        </span>
        <span className="example-text">
          <span className="example-title" title={name}>
            {name}
          </span>
          <span
            className="progress"
            role="progressbar"
            aria-label={`Uploading ${name}`}
            aria-valuenow={Math.round(progress * 100)}
            aria-valuemin={0}
            aria-valuemax={100}
          >
            <span style={{ transform: `scaleX(${progress})` }} />
          </span>
        </span>
      </div>
    );
  }

  if (ref) {
    const secs = ref.duration ? `${Math.round(ref.duration)} s. ` : "";
    return (
      <div className="example is-set">
        <video
          className="example-thumb"
          src={ref.url ? `${ref.url}#t=0.5` : undefined}
          muted
          playsInline
          preload="metadata"
          aria-hidden
        />
        <span className="example-text">
          <span className="example-title" title={ref.filename}>
            {ref.filename}
          </span>
          <span className="muted small">
            {secs}Your video copies its pace and look.
          </span>
          {error && <span className="brief-error small">{error}</span>}
        </span>
        <span className="row-actions">
          <Button disabled={locked} onClick={() => input.current?.click()}>
            Replace
          </Button>
          <IconButton
            icon="trash"
            label="Remove the example video"
            disabled={locked}
            onClick={() => void remove()}
          />
        </span>
        {picker}
      </div>
    );
  }

  return (
    <div className="example">
      <span className="example-thumb is-empty" aria-hidden>
        <Icon name="film" />
      </span>
      <span className="example-text">
        <span className="example-title">Add an example video</span>
        <span className="muted small">
          A video you like. Yours will copy its pace and look.
        </span>
        {error && <span className="brief-error small">{error}</span>}
      </span>
      <Button
       
        icon="upload"
        disabled={locked}
        onClick={() => input.current?.click()}
      >
        Choose video
      </Button>
      {picker}
    </div>
  );
}
