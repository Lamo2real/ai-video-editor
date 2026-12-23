import { useCallback, useEffect, useRef, useState } from "react";
import type { Project } from "../api/types";
import { useServices, errorMessage } from "../services";
import { go } from "../router";
import { Icon } from "../components/Icon";
import { Notice, Button } from "../components/ui";
import { MoreMenu } from "../components/MoreMenu";
import { DeleteVideo } from "../components/DeleteVideo";
import { sameEdl } from "../lib/draft";
import { useActingAs } from "../lib/actingAs";
import { STEPS, firstStep, isLinked, landing, reachable, stepState, type StepId } from "../lib/steps";
import { useResolve, type ResolveLink } from "../lib/useResolve";
import { AddClips } from "./steps/AddClips";
import { ConnectStep } from "./steps/ConnectStep";
import { MakeVideo } from "./steps/MakeVideo";
import { Review } from "./steps/Review";
import { Voiceover } from "./steps/Voiceover";
import { Done } from "./steps/Done";
import { Publish } from "./steps/Publish";

export const POLL_MS = 3000;

export type StepProps = {
  project: Project;
  setProject: (p: Project) => void;
  goTo: (s: StepId) => void;
  resolve: ResolveLink;
  /** A computer with DaVinci Resolve is paired, even if it is asleep right now. */
  linked: boolean;
  /** The saved edit is newer than the video. */
  unrendered: boolean;
};

export function ProjectFlow({ id }: { id: string }) {
  const { api } = useServices();
  const [project, setProjectState] = useState<Project | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStep] = useState<StepId>("clips");
  const [editingTitle, setEditingTitle] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const loaded = useRef(false);
  const [placed, setPlaced] = useState(false);

  const setProject = useCallback((p: Project) => setProjectState(p), []);

  // Videos of someone else are edited on their computer, which only they can see and connect.
  const acting = useActingAs() !== null;
  const processing = project?.status === "processing";
  const resolve = useResolve(processing ? 5000 : step === "davinci" || step === "make" ? 10000 : null, !acting);
  const linked = acting || isLinked(resolve.connection);
  // The edit the current video was made from. When the saved edit moves on without a new video (DaVinci Resolve was
  // not connected, or the work was cancelled), the person can still ask for the update.
  const shown = useRef<{ at: string; edl: Project["edl"] } | null>(null);
  const at = project?.render?.renderedAt;
  if (project && !processing && at && shown.current?.at !== at) shown.current = { at, edl: project.edl };
  const unrendered = !processing && shown.current !== null && !sameEdl(shown.current.edl, project?.edl ?? null);

  // Where to start depends on the connection, so wait for the first answer about it too.
  const [settled, setSettled] = useState(acting);
  useEffect(() => {
    const t = setTimeout(() => setSettled(true), 4000);
    return () => clearTimeout(t);
  }, []);
  useEffect(() => {
    if (resolve.connection || resolve.error) setSettled(true);
  }, [resolve.connection, resolve.error]);

  useEffect(() => {
    api.getProject(id).then(setProjectState, (e) => setError(errorMessage(e)));
  }, [api, id]);

  useEffect(() => {
    if (!project || !settled || loaded.current) return;
    loaded.current = true;
    setStep(firstStep(project, linked));
    setPlaced(true);
  }, [project, settled, linked]);

  // Poll while the backend works on the video or is posting it.
  const posting = Boolean(project?.publications?.some((p) => p.status === "queued" || p.status === "publishing"));
  useEffect(() => {
    if (!processing && !posting) return;
    const t = setInterval(() => {
      api.getProject(id).then(setProjectState, () => {});
    }, POLL_MS);
    return () => clearInterval(t);
  }, [api, id, processing, posting]);

  // When a fresh video finishes, show it straight away. A cancelled one leaves the person where they are.
  const last = useRef(project);
  useEffect(() => {
    const before = last.current;
    last.current = project;
    const fresh = project?.render && project.render.renderedAt !== before?.render?.renderedAt;
    if (before?.status === "processing" && project?.status === "ready" && fresh && step === "make") setStep("review");
  }, [project, step]);

  if (error && !project) {
    return (
      <section className="flow">
        <Notice>{error}</Notice>
        <Button icon="back" onClick={() => go({ name: "home" })}>Back to your videos</Button>
      </section>
    );
  }
  if (!project || !placed) return <section className="flow" aria-busy="true"><div className="skeleton block" /></section>;

  const goTo = (s: StepId) => setStep(landing(s, linked));
  const props: StepProps = { project, setProject, goTo, resolve, linked, unrendered };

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
        <MoreMenu label="More for this video">
          {(close) => (
            <>
              <button type="button" role="menuitem" onClick={() => (close(), setEditingTitle(true))}>
                <Icon name="edit" size={18} /> Rename
              </button>
              <button type="button" role="menuitem" className="is-danger" onClick={() => (close(), setDeleting(true))}>
                <Icon name="trash" size={18} /> Delete
              </button>
            </>
          )}
        </MoreMenu>
      </div>
      {deleting && <DeleteVideo project={project} onClose={() => setDeleting(false)} onDeleted={() => go({ name: "home" })} />}

      <nav className="stepbar" aria-label="Steps">
        <ol>
          {STEPS.map((s, i) => {
            const state = stepState(s.id, step, linked);
            return (
              <li key={s.id} className={`step step-${state}`}>
                <button
                  disabled={!reachable(s.id, project, linked) || s.id === step}
                  aria-current={s.id === step ? "step" : undefined}
                  onClick={() => setStep(s.id)}
                >
                  <span className="step-dot">{state === "done" ? <Icon name="check" size={14} /> : i + 1}</span>
                  <span className="step-label">{s.label}</span>
                  {state === "done" && <span className="sr-only">, done</span>}
                </button>
              </li>
            );
          })}
        </ol>
      </nav>

      {error && <Notice>{error}</Notice>}
      {/* The last change failed, but the video from before is still there. */}
      {project.status === "ready" && project.error && (step === "make" || step === "review" || step === "voiceover") && (
        <Notice>{project.error}</Notice>
      )}

      <div className="flow-body">
        {step === "clips" && <AddClips {...props} />}
        {step === "davinci" && <ConnectStep {...props} />}
        {step === "make" && <MakeVideo {...props} />}
        {step === "review" && <Review {...props} />}
        {step === "voiceover" && <Voiceover {...props} />}
        {step === "done" && <Done {...props} />}
        {step === "publish" && <Publish {...props} />}
      </div>
    </section>
  );
}
