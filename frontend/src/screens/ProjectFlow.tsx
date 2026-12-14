import { useCallback, useEffect, useRef, useState } from "react";
import type { Project } from "../api/types";
import { useServices, errorMessage } from "../services";
import { go } from "../router";
import { Icon } from "../components/Icon";
import { Notice, Button } from "../components/ui";
import { AddClips } from "./steps/AddClips";
import { MakeVideo } from "./steps/MakeVideo";
import { Review } from "./steps/Review";
import { Voiceover } from "./steps/Voiceover";
import { Done } from "./steps/Done";
import { Publish } from "./steps/Publish";

export type StepId = 1 | 2 | 3 | 4 | 5 | 6;
const STEPS: { id: StepId; label: string }[] = [
  { id: 1, label: "Add clips" },
  { id: 2, label: "Make video" },
  { id: 3, label: "Check it" },
  { id: 4, label: "Voiceover" },
  { id: 5, label: "Done" },
  { id: 6, label: "Post it" },
];

export const POLL_MS = 3000;

function firstStep(p: Project): StepId {
  if (!p.clips.some((c) => c.status === "uploaded")) return 1;
  if (!p.render || p.status === "processing") return p.stage === "voiceover" ? 4 : 2;
  return p.publications?.length ? 6 : 3;
}

export type StepProps = {
  project: Project;
  setProject: (p: Project) => void;
  goTo: (s: StepId) => void;
};

export function ProjectFlow({ id }: { id: string }) {
  const { api } = useServices();
  const [project, setProjectState] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState<StepId>(1);
  const [editingTitle, setEditingTitle] = useState(false);
  const loaded = useRef(false);

  const setProject = useCallback((p: Project) => setProjectState(p), []);

  useEffect(() => {
    api.getProject(id).then(
      (p) => {
        setProjectState(p);
        if (!loaded.current) setStep(firstStep(p));
        loaded.current = true;
      },
      (e) => setError(errorMessage(e)),
    );
  }, [api, id]);

  // Poll while the backend works on the video or is posting it.
  const processing = project?.status === "processing";
  const posting = Boolean(project?.publications?.some((p) => p.status === "queued" || p.status === "publishing"));
  useEffect(() => {
    if (!processing && !posting) return;
    const t = setInterval(() => {
      api.getProject(id).then(setProjectState, () => {});
    }, POLL_MS);
    return () => clearInterval(t);
  }, [api, id, processing, posting]);

  // When a fresh video finishes, show it straight away.
  const prevStatus = useRef(project?.status);
  useEffect(() => {
    if (prevStatus.current === "processing" && project?.status === "ready" && step === 2) setStep(3);
    prevStatus.current = project?.status;
  }, [project?.status, step]);

  if (error && !project) {
    return (
      <section className="flow">
        <Notice>{error}</Notice>
        <Button icon="back" onClick={() => go({ name: "home" })}>Back to your videos</Button>
      </section>
    );
  }
  if (!project) return <section className="flow" aria-busy="true"><div className="skeleton block" /></section>;

  const hasClips = project.clips.some((c) => c.status === "uploaded");
  const reachable = (s: StepId) => s === 1 || (s === 2 ? hasClips : Boolean(project.render) && !processing);

  const props: StepProps = { project, setProject, goTo: setStep };

  async function rename(title: string) {
    setEditingTitle(false);
    const t = title.trim();
    if (!t || t === project!.title) return;
    try {
      setProjectState(await api.renameProject(project!.id, t));
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <section className="flow">
      <div className="flow-head">
        <button className="icon-btn" aria-label="Back to your videos" title="Back to your videos" onClick={() => go({ name: "home" })}>
          <Icon name="back" />
        </button>
        {editingTitle ? (
          <input
            className="title-input"
            defaultValue={project.title}
            autoFocus
            aria-label="Video name"
            onBlur={(e) => rename(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") (e.target as HTMLInputElement).blur();
              if (e.key === "Escape") setEditingTitle(false);
            }}
          />
        ) : (
          <button className="title-btn" onClick={() => setEditingTitle(true)} title="Rename">
            {project.title}
          </button>
        )}
      </div>

      <nav className="stepbar" aria-label="Steps">
        <ol>
          {STEPS.map((s) => {
            const state = s.id === step ? "current" : s.id < step ? "done" : "todo";
            return (
              <li key={s.id} className={`step step-${state}`}>
                <button
                  disabled={!reachable(s.id) || s.id === step}
                  aria-current={s.id === step ? "step" : undefined}
                  onClick={() => setStep(s.id)}
                >
                  <span className="step-dot">{state === "done" ? <Icon name="check" size={14} /> : s.id}</span>
                  <span className="step-label">{s.label}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      {error && <Notice>{error}</Notice>}

      <div className="flow-body">
        {step === 1 && <AddClips {...props} />}
        {step === 2 && <MakeVideo {...props} />}
        {step === 3 && <Review {...props} />}
        {step === 4 && <Voiceover {...props} />}
        {step === 5 && <Done {...props} />}
        {step === 6 && <Publish {...props} />}
      </div>
    </section>
  );
}
