import { useMemo, useRef, useState } from "react";
import type { StepProps } from "../ProjectFlow";
import type { Caption, Edl, Project, Segment, SfxName, Transition } from "../../api/types";
import { useServices, errorMessage } from "../../services";
import { Button, IconButton, Notice } from "../../components/ui";
import { Icon, type IconName } from "../../components/Icon";
import { AskAi } from "./AskAi";
import { Progress } from "./Progress";
import { followServer, sameEdl } from "../../lib/draft";
import type { RunKind } from "../../lib/stages";
import {
  MAX_SEGMENT, clampSegment, formatSeconds, hasZoom, moveItem, segmentLength, speedOf, totalDuration,
  validateEdl, withSpeed, withZoomStrength, zoomStrength,
} from "../../lib/edl";

const SFX: { value: SfxName | ""; label: string }[] = [
  { value: "", label: "No sound" },
  { value: "whoosh", label: "Whoosh" },
  { value: "pop", label: "Pop" },
  { value: "riser", label: "Riser" },
];

const SPEEDS: { value: number; label: string }[] = [
  { value: 1, label: "Normal" },
  { value: 2, label: "2× faster" },
  { value: 4, label: "4× timelapse" },
  { value: 6, label: "6× timelapse" },
  { value: 8, label: "8× timelapse" },
  { value: 10, label: "10× timelapse" },
  { value: 12, label: "12× timelapse" },
];

const TRANSITIONS: { value: Transition; label: string }[] = [
  { value: "cut", label: "Straight cut" },
  { value: "whip", label: "Whip" },
  { value: "zoom", label: "Zoom through" },
  { value: "dip", label: "Dip to black" },
];

const TRANSITION_TAG: Record<Transition, string> = { cut: "", whip: "Whip", zoom: "Zoom through", dip: "Dip" };

/**
 * The finished video's address. The server signs a new one with every answer, so keep the first one for each
 * render: a new address would make the player start over while the app asks for progress.
 */
export function useRenderUrl({ render }: Project): string {
  return useMemo(() => render?.url ?? "", [render?.renderedAt]);
}

export function Player({ src, videoRef, muted }: { src: string; videoRef?: React.Ref<HTMLVideoElement>; muted?: boolean }) {
  return (
    <div className="player">
      {src ? (
        <video ref={videoRef} src={src} controls playsInline preload="metadata" muted={muted} />
      ) : (
        <div className="player-empty"><Icon name="film" size={32} /></div>
      )}
    </div>
  );
}

function Stepper({ label, value, step, min, max, onChange }: {
  label: string; value: number; step: number; min: number; max: number; onChange: (v: number) => void;
}) {
  const set = (v: number) => onChange(Math.round(Math.min(max, Math.max(min, v)) * 100) / 100);
  return (
    <div className="stepper" role="group" aria-label={label}>
      <span className="stepper-label">{label}</span>
      <div className="stepper-control">
        <button type="button" aria-label={`${label} earlier`} onClick={() => set(value - step)} disabled={value <= min}>−</button>
        <output>{formatSeconds(value)}</output>
        <button type="button" aria-label={`${label} later`} onClick={() => set(value + step)} disabled={value >= max}>+</button>
      </div>
    </div>
  );
}

type Tab = "ask" | "shots" | "captions";
const TABS: { id: Tab; label: string; icon: IconName }[] = [
  { id: "ask", label: "Ask AI", icon: "chat" },
  { id: "shots", label: "Shots", icon: "film" },
  { id: "captions", label: "Captions", icon: "text" },
];

export function Review(props: StepProps) {
  const { project, setProject, goTo, unrendered } = props;
  const { api } = useServices();
  const [draft, setDraft] = useState<Edl | null>(() => (project.edl ? structuredClone(project.edl) : null));
  // The server's edit that the draft started from, and a count that remounts the caption boxes when it is replaced.
  const [base, setBase] = useState<Edl | null>(project.edl);
  const [version, setVersion] = useState(0);
  const [tab, setTab] = useState<Tab>("ask");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState<RunKind | undefined>();
  const video = useRef<HTMLVideoElement>(null);
  const url = useRenderUrl(project);

  // The AI or another device changed the edit: follow it, unless there are unsaved hand edits.
  if (base !== project.edl) {
    if (!sameEdl(base, project.edl)) {
      const next = followServer(draft, base, project.edl);
      if (next !== draft) {
        setDraft(next);
        setVersion((v) => v + 1);
      }
    }
    setBase(project.edl);
  }

  const clips = useMemo(() => new Map(project.clips.map((c) => [c.id, c])), [project.clips]);
  const dirty = draft !== null && !sameEdl(draft, project.edl);
  const problems = draft ? validateEdl(draft, new Set(clips.keys())) : [];
  const processing = project.status === "processing";

  if (!draft || !project.render) {
    return (
      <div className="step-panel">
        {processing ? (
          <Progress {...props} />
        ) : (
          <>
            <Notice tone="info">Make your video first, then you can check and change it here.</Notice>
            <Button variant="primary" size="lg" onClick={() => goTo("make")}>Go to Make video</Button>
          </>
        )}
      </div>
    );
  }

  const setSegments = (segments: Segment[]) => setDraft({ ...draft, segments });
  const updateSegment = (i: number, s: Segment) => {
    const next = draft.segments.slice();
    next[i] = clampSegment(s, clips.get(s.clipId)?.duration ?? null);
    setSegments(next);
  };
  const updateCaption = (i: number, c: Caption) => {
    const next = draft.captions.slice();
    next[i] = c;
    setDraft({ ...draft, captions: next });
  };

  // Where each shot starts in the finished video, so tapping a shot can jump there.
  let t = 0;
  const starts = draft.segments.map((s) => {
    const at = t;
    t += segmentLength(s);
    return at;
  });

  /** Saves the hand edits without making the video again. */
  async function saveDraft() {
    const sent = draft!;
    const saved = await api.saveEdl(project.id, sent);
    // The server may have re-timed the captions: what was sent now counts as the starting point.
    setBase(sent);
    setProject(saved);
    return saved;
  }

  function dropDraft() {
    setDraft(structuredClone(project.edl));
    setVersion((v) => v + 1);
  }

  async function update() {
    setBusy(true);
    setError(null);
    try {
      if (dirty) await saveDraft();
      const p = await api.render(project.id);
      setKind("render");
      setProject(p);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="review">
      <div className="review-player">
        <Player src={url} videoRef={video} />
        <p className="muted center">{formatSeconds(totalDuration(draft))} long, {draft.segments.length} shots</p>
      </div>

      <div className="review-editor">
        <div className="step-intro">
          <h2>Check your video</h2>
          <p>Happy with it? Go to the next step. Want a change? Ask the AI, or tap a shot or a caption.</p>
          <p className="muted small edited-by">
            {project.planModel ? `Edited by ${project.planModel}` : "Edited by Cutline's built-in editor"}
            {project.userEdited ? ", then changed by you" : ""}
          </p>
        </div>

        <div className="segmented" role="tablist" aria-label="What to change">
          {TABS.map((x, i) => (
            <button
              key={x.id}
              id={`tab-${x.id}`}
              role="tab"
              aria-selected={tab === x.id}
              aria-controls="review-tab"
              tabIndex={tab === x.id ? 0 : -1}
              onClick={() => setTab(x.id)}
              onKeyDown={(e) => {
                const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
                if (!step) return;
                const next = TABS[(i + step + TABS.length) % TABS.length].id;
                setTab(next);
                document.getElementById(`tab-${next}`)?.focus();
              }}
            >
              <Icon name={x.icon} size={18} /> {x.label}
            </button>
          ))}
        </div>

        {error && <Notice>{error}</Notice>}

        <div id="review-tab" role="tabpanel" aria-labelledby={`tab-${tab}`}>
        {tab === "ask" ? (
          <AskAi
            {...props}
            kind={kind}
            dirty={dirty}
            canSave={problems.length === 0}
            saveDraft={saveDraft}
            dropDraft={dropDraft}
            onSent={() => setKind("prompt")}
          />
        ) : processing ? (
          <Progress {...props} kind={kind} />
        ) : tab === "shots" ? (
          <ol className="shot-list">
            {draft.segments.map((s, i) => {
              const clip = clips.get(s.clipId);
              const isOpen = open === s.id;
              const issue = problems.find((p) => p.segmentId === s.id);
              return (
                <li key={s.id} className={`shot ${isOpen ? "is-open" : ""} ${issue ? "has-issue" : ""}`}>
                  <button
                    className="shot-head"
                    aria-expanded={isOpen}
                    onClick={() => {
                      setOpen(isOpen ? null : s.id);
                      if (video.current) video.current.currentTime = starts[i];
                    }}
                  >
                    <span className="shot-num">{i + 1}</span>
                    <span className="shot-name">{clip?.filename ?? "Missing clip"}</span>
                    <span className="shot-tags">
                      {speedOf(s) > 1 && <span className="shot-badge">{speedOf(s)}×</span>}
                      {i > 0 && s.transition && s.transition !== "cut" && <span className="shot-badge">{TRANSITION_TAG[s.transition]}</span>}
                      {hasZoom(s) && <Icon name="zoom" size={16} label="Zoom" />}
                      {s.sfx && <Icon name="sound" size={16} label={`Sound: ${s.sfx}`} />}
                    </span>
                    <span className="shot-len">{formatSeconds(segmentLength(s))}</span>
                    <Icon name={isOpen ? "up" : "down"} size={18} />
                  </button>
                  {isOpen && (
                    <div className="shot-body">
                      {issue && <p className="field-error">{issue.message}</p>}
                      <div className="shot-grid">
                        <Stepper label="Starts at" value={s.in} step={0.1} min={0} max={Math.max(0, (clip?.duration ?? s.out) - 0.3)} onChange={(v) => updateSegment(i, { ...s, in: v, out: Math.max(s.out, v + 0.3) })} />
                        <Stepper label="Ends at" value={s.out} step={0.1} min={s.in + 0.3} max={Math.min(clip?.duration ?? Infinity, s.in + MAX_SEGMENT * speedOf(s))} onChange={(v) => updateSegment(i, { ...s, out: v })} />
                      </div>
                      <div className="control-row">
                        <label className="switch">
                          <input
                            type="checkbox"
                            checked={hasZoom(s)}
                            onChange={(e) => updateSegment(i, withZoomStrength(s, e.target.checked ? 0.3 : 0))}
                          />
                          <span>Zoom in</span>
                        </label>
                        {hasZoom(s) && (
                          <label className="slider">
                            <span>Strength</span>
                            <input
                              type="range"
                              min={0.1}
                              max={1}
                              step={0.05}
                              value={zoomStrength(s)}
                              onChange={(e) => updateSegment(i, withZoomStrength(s, Number(e.target.value)))}
                            />
                          </label>
                        )}
                      </div>
                      <div className="shot-grid">
                        <label className="select-field">
                          <span>Speed</span>
                          <select value={speedOf(s)} onChange={(e) => updateSegment(i, withSpeed(s, Number(e.target.value), clip?.duration ?? null))}>
                            {!SPEEDS.some((o) => o.value === speedOf(s)) && <option value={speedOf(s)}>{speedOf(s)}× timelapse</option>}
                            {SPEEDS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                          </select>
                        </label>
                        {i > 0 && (
                          <label className="select-field">
                            <span>From the shot before</span>
                            <select value={s.transition ?? "cut"} onChange={(e) => updateSegment(i, { ...s, transition: e.target.value as Transition })}>
                              {TRANSITIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                            </select>
                          </label>
                        )}
                      </div>
                      {speedOf(s) > 1 && <p className="muted small">Timelapse shots play without their own sound or captions.</p>}
                      <label className="select-field">
                        <span>Sound effect</span>
                        <select value={s.sfx ?? ""} onChange={(e) => updateSegment(i, { ...s, sfx: (e.target.value || null) as SfxName | null })}>
                          {SFX.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                        </select>
                      </label>
                      <div className="shot-actions">
                        <IconButton icon="up" label="Move shot earlier" disabled={i === 0} onClick={() => setSegments(moveItem(draft.segments, i, -1))} />
                        <IconButton icon="down" label="Move shot later" disabled={i === draft.segments.length - 1} onClick={() => setSegments(moveItem(draft.segments, i, 1))} />
                        <Button variant="danger" icon="trash" onClick={() => setSegments(draft.segments.filter((x) => x.id !== s.id))}>
                          Remove shot
                        </Button>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        ) : (
          <CaptionEditor key={version} captions={draft.captions} onChange={updateCaption} onSeek={(t) => video.current && (video.current.currentTime = t)} />
        )}
        </div>

        {problems.some((p) => !p.segmentId) && <Notice>{problems.find((p) => !p.segmentId)!.message}</Notice>}

        {!processing && (
          <div className={`step-actions ${tab === "ask" ? "" : "sticky"}`}>
            {dirty || unrendered ? (
              <>
                <Button variant="primary" size="lg" busy={busy} disabled={problems.length > 0} onClick={update}>
                  {dirty ? "Save and update video" : "Update video"}
                </Button>
                {dirty && <Button variant="ghost" onClick={dropDraft}>Undo my changes</Button>}
                {!dirty && <span className="muted small">Your changes are saved, but not in the video yet.</span>}
              </>
            ) : (
              <>
                <Button variant="primary" size="lg" onClick={() => goTo("voiceover")}>Next: add a voiceover</Button>
                <Button variant="ghost" onClick={() => goTo("done")}>Skip, it is finished</Button>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function CaptionEditor({ captions, onChange, onSeek }: {
  captions: Caption[]; onChange: (i: number, c: Caption) => void; onSeek: (t: number) => void;
}) {
  if (captions.length === 0) return <p className="muted">This video has no captions.</p>;
  return (
    <>
      <p className="muted small">Tap a word to make it big and bold. Change the text in the box.</p>
      <ol className="caption-list">
        {captions.map((c, i) => (
          <li key={i} className="caption">
            <div className="caption-words">
              {c.words.map((w, j) => (
                <button
                  key={j}
                  className={`word ${w.emphasis ? "is-big" : ""}`}
                  aria-pressed={w.emphasis}
                  onClick={() => {
                    onSeek(w.start);
                    const words = c.words.slice();
                    words[j] = { ...w, emphasis: !w.emphasis };
                    onChange(i, { ...c, words });
                  }}
                >
                  {w.text}
                </button>
              ))}
            </div>
            <input
              className="caption-input"
              aria-label={`Caption ${i + 1} text`}
              defaultValue={c.words.map((w) => w.text).join(" ")}
              onBlur={(e) => {
                const texts = e.target.value.trim().split(/\s+/).filter(Boolean);
                if (texts.join(" ") === c.words.map((w) => w.text).join(" ")) return;
                // New wording: spread the words evenly over the same time span.
                const span = (c.end - c.start) / Math.max(1, texts.length);
                const words = texts.map((text, k) => ({
                  text,
                  start: Math.round((c.start + k * span) * 100) / 100,
                  end: Math.round((c.start + (k + 1) * span) * 100) / 100,
                  emphasis: c.words.find((w) => w.text.toLowerCase() === text.toLowerCase())?.emphasis ?? false,
                }));
                onChange(i, { ...c, words });
              }}
            />
          </li>
        ))}
      </ol>
    </>
  );
}
