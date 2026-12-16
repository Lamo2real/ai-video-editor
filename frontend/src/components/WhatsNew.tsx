import { useEffect, useRef, useState } from "react";
import { go } from "../router";
import { isMock } from "../config";
import { KIND_LABEL, LATEST, RELEASES, forViewer, isNewBuild, unseenReleases, type Change, type ChangeKind, type Release } from "../lib/releases";
import { shortDate } from "../lib/format";
import { Button } from "./ui";
import { Icon } from "./Icon";

declare const __BUILD_ID__: string;
const RUNNING = typeof __BUILD_ID__ === "string" ? __BUILD_ID__ : "dev";
const SEEN_KEY = "cutline.releaseSeen";
const CHECK_EVERY_MS = 5 * 60 * 1000;
const ORDER: ChangeKind[] = ["added", "changed", "fixed", "removed"];

// Settings can ask for the full list; the shell owns the one dialog.
const openers = new Set<() => void>();
export function openWhatsNew() {
  openers.forEach((o) => o());
}

/** Polls for a newer deploy, while the app is open, without caching. */
function useNewVersion() {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    // Demo data: set localStorage "cutline.fakeUpdate" to "1" to see the notice.
    if (isMock) return void setReady(localStorage.getItem("cutline.fakeUpdate") === "1");
    if (RUNNING === "dev") return;
    let stop = false;
    const check = async () => {
      try {
        const res = await fetch(`/version.json?t=${Date.now()}`, { cache: "no-store" });
        const { build } = (await res.json()) as { build?: string };
        if (!stop && isNewBuild(build, RUNNING)) setReady(true);
      } catch {
        // Offline or mid-deploy: try again next time.
      }
    };
    const onVisible = () => document.visibilityState === "visible" && void check();
    const timer = window.setInterval(check, CHECK_EVERY_MS);
    document.addEventListener("visibilitychange", onVisible);
    void check();
    return () => {
      stop = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);
  return ready;
}

/**
 * Brings a changed part of the app into view and rings it. Returns a function that removes the ring;
 * without `hold` the ring fades by itself after a few seconds.
 */
function spotlight(selector: string, hold = false): () => void {
  let tries = 0;
  let el: HTMLElement | null = null;
  let timer = 0;
  const find = () => {
    // Wait for the real content: placeholders shown while loading get replaced.
    // The same part can exist twice (sidebar on desktop, top bar on phones): take the one on screen.
    const found = [...document.querySelectorAll<HTMLElement>(selector)].find((e) => e.offsetParent !== null) ?? null;
    const loading = !found || found.closest('[aria-busy="true"]') || found.querySelector(".skeleton");
    if (loading) return void (timer = ++tries < 50 ? window.setTimeout(find, 100) : 0);
    el = found;
    // During the walk-through the card sits at the bottom, so bring the part to the top, clear of it.
    if (hold) el.style.scrollMarginTop = "88px";
    el.scrollIntoView({ behavior: "smooth", block: hold ? "start" : "center" });
    el.classList.remove("is-spotlit", "is-spotlit-hold");
    void el.offsetWidth;
    el.classList.add(hold ? "is-spotlit-hold" : "is-spotlit");
    if (!hold) timer = window.setTimeout(() => el?.classList.remove("is-spotlit"), 4200);
  };
  find();
  return () => {
    window.clearTimeout(timer);
    el?.classList.remove("is-spotlit", "is-spotlit-hold");
  };
}

const sorted = (r: Release) => [...r.changes].sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind));
const canShow = (c: Change) => Boolean(c.to || c.spot);

/** One change at a time: opens its screen, rings it and says what it is. */
function Tour({ steps, onDone }: { steps: Change[]; onDone: () => void }) {
  const [i, setI] = useState(0);
  const step = steps[i];
  const last = i === steps.length - 1;

  useEffect(() => {
    if (step.to) go(step.to);
    if (!step.spot) return;
    let clear = () => {};
    // Let the new screen mount before looking for the part to ring.
    const t = window.setTimeout(() => (clear = spotlight(step.spot!, true)), 60);
    return () => {
      window.clearTimeout(t);
      clear();
    };
  }, [step]);

  return (
    <div className="tour glass" role="dialog" aria-live="polite" aria-label="What's new, step by step">
      <div className="tour-top">
        <span className={`wn-kind wn-${step.kind}`}>{KIND_LABEL[step.kind]}</span>
        <span className="muted small">{i + 1} of {steps.length}</span>
      </div>
      <p className="tour-text">{step.text}</p>
      <div className="tour-actions">
        <Button variant="ghost" onClick={onDone}>{last ? "Close" : "Skip"}</Button>
        {i > 0 && <Button onClick={() => setI(i - 1)}>Back</Button>}
        <Button variant="primary" onClick={() => (last ? onDone() : setI(i + 1))}>{last ? "Done" : "Next"}</Button>
      </div>
    </div>
  );
}

export function WhatsNew({ owner }: { owner: boolean }) {
  const updateReady = useNewVersion();
  const [unseen, setShown] = useState<Release[]>(() => {
    const seen = localStorage.getItem(SEEN_KEY);
    if (!seen) localStorage.setItem(SEEN_KEY, LATEST.id);
    return unseenReleases(seen);
  });
  const [all, setAll] = useState(false);
  const [tour, setTour] = useState<Change[] | null>(null);
  const ref = useRef<HTMLDialogElement>(null);
  const shown = forViewer(unseen, owner);
  const open = shown.length > 0;
  const tourSteps = shown.flatMap(sorted).filter(canShow);

  useEffect(() => {
    const o = () => (setAll(true), setShown(RELEASES));
    openers.add(o);
    return () => void openers.delete(o);
  }, []);

  useEffect(() => {
    const d = ref.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);

  const close = () => {
    localStorage.setItem(SEEN_KEY, LATEST.id);
    setShown([]);
    setAll(false);
  };

  const showMe = (c: Change) => {
    close();
    if (c.to) go(c.to);
    if (c.spot) spotlight(c.spot);
  };

  const startTour = () => {
    const steps = tourSteps;
    close();
    setTour(steps);
  };

  return (
    <>
      {updateReady && !open && !tour && (
        <div className="update-bar glass" role="status">
          <Icon name="redo" />
          <span>
            <strong>A new version of Cutline is ready</strong>
            <span className="muted small">Refresh to get it. Cutline will show you what changed.</span>
          </span>
          <Button variant="primary" onClick={() => location.reload()}>Refresh</Button>
        </div>
      )}

      {tour && tour.length > 0 && <Tour steps={tour} onDone={() => setTour(null)} />}

      <dialog ref={ref} className="whats-new" aria-labelledby="whats-new-title" onCancel={(e) => (e.preventDefault(), close())}>
        <div className="wn-head">
          <div>
            <span className="wn-kicker">{all ? "Recent updates" : "Cutline was updated"}</span>
            <h2 id="whats-new-title">What's new</h2>
          </div>
          <Button variant="ghost" icon="close" aria-label="Close" onClick={close} />
        </div>

        <div className="wn-body">
          {shown.map((r) => (
            <section key={r.id} className="wn-release">
              <div className="wn-release-head">
                <h3>{r.title}</h3>
                <span className="muted small">{shortDate(r.date)}</span>
              </div>
              <ul className="wn-changes">
                {sorted(r).map((c, i) => (
                  <li key={i} className="wn-change">
                    <span className={`wn-kind wn-${c.kind}`}>{KIND_LABEL[c.kind]}</span>
                    <span className="wn-text">
                      {c.text}
                      {canShow(c) && (
                        <button type="button" className="wn-show" onClick={() => showMe(c)}>
                          Show me
                        </button>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>

        <div className="wn-foot">
          {!all && tourSteps.length > 0 ? (
            <>
              <Button variant="ghost" onClick={close}>Not now</Button>
              <Button variant="primary" size="lg" onClick={startTour}>Show me what's new</Button>
            </>
          ) : (
            <Button variant="primary" size="lg" onClick={close}>Got it</Button>
          )}
        </div>
      </dialog>
    </>
  );
}
