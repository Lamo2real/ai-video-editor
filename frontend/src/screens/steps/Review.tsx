import { useMemo, useRef, useState } from "react";
import type { StepProps } from "../ProjectFlow";
import type { Caption, Edl, Segment, SfxName, Transition } from "../../api/types";
import { useServices, errorMessage } from "../../services";
import { Button, IconButton, Notice } from "../../components/ui";
import { Icon } from "../../components/Icon";
import { Progress } from "./Progress";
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

export function Review({ project, setProject, goTo }: StepProps) {
  const { api } = useServices();
  const [draft, setDraft] = useState<Edl | null>(() => (project.edl ? structuredClone(project.edl) : null));
  const [tab, setTab] = useState<"shots" | "captions">("shots");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const video = useRef<HTMLVideoElement>(null);

  const clips = useMemo(() => new Map(project.clips.map((c) => [c.id, c])), [project.clips]);
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(project.edl);
  const problems = draft ? validateEdl(draft, new Set(clips.keys())) : [];
  const processing = project.status === "processing";

  if (processing) {
    return (
      <div className="step-panel">
        <div className="step-intro"><h2>Updating your video</h2><p>Your changes are being put together.</p></div>
        <Progress project={project} />
      </div>
    );
  }
  if (!draft || !project.render) {
    return (
      <div className="step-panel">
        <Notice tone="info">Make your video first, then you can check and change it here.</Notice>
        <Button variant="primary" size="lg" onClick={() => goTo(2)}>Go to Make video</Button>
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

  async function save() {
    if (!draft) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveEdl(project.id, draft);
      setProject(await api.render(project.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="review">
      <div className="review-player">
        <Player src={project.render.url} videoRef={video} />
        <p className="muted center">{formatSeconds(totalDuration(draft))} long, {draft.segments.length} shots</p>
      </div>

      <div className="review-editor">
        <div className="step-intro">
          <h2>Check your video</h2>
          <p>Happy with it? Go to the next step. Want a change? Tap a shot or a caption.</p>
          <p className="muted small edited-by">
            {project.planModel ? `Edited by ${project.planModel}` : "Edited by Cutline's built-in editor"}
            {project.userEdited ? ", then changed by you" : ""}
          </p>
        </div>

        <div className="segmented" role="tablist" aria-label="What to change">
          <button role="tab" aria-selected={tab === "shots"} onClick={() => setTab("shots")}>
            <Icon name="film" size={18} /> Shots
          </button>
          <button role="tab" aria-selected={tab === "captions"} onClick={() => setTab("captions")}>
            <Icon name="text" size={18} /> Captions
          </button>
        </div>

        {error && <Notice>{error}</Notice>}

        {tab === "shots" ? (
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
          <CaptionEditor captions={draft.captions} onChange={updateCaption} onSeek={(t) => video.current && (video.current.currentTime = t)} />
        )}

        {problems.some((p) => !p.segmentId) && <Notice>{problems.find((p) => !p.segmentId)!.message}</Notice>}

        <div className="step-actions sticky">
          {dirty ? (
            <>
              <Button variant="primary" size="lg" busy={busy} disabled={problems.length > 0} onClick={save}>
                Save and update video
              </Button>
              <Button variant="ghost" onClick={() => setDraft(structuredClone(project.edl))}>Undo my changes</Button>
            </>
          ) : (
            <>
              <Button variant="primary" size="lg" onClick={() => goTo(4)}>Next: add a voiceover</Button>
              <Button variant="ghost" onClick={() => goTo(5)}>Skip, it is finished</Button>
            </>
          )}
        </div>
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
