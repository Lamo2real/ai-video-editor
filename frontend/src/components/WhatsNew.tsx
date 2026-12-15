import { useEffect, useRef, useState } from "react";
import { go } from "../router";
import { isMock } from "../config";
import { KIND_LABEL, LATEST, RELEASES, isNewBuild, unseenReleases, type Change, type ChangeKind, type Release } from "../lib/releases";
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
    if (isMock || RUNNING === "dev") return;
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

/** Brings a changed part of the app into view and rings it for a few seconds. */
function spotlight(selector: string) {
  let tries = 0;
  const find = () => {
    // Wait for the real content: placeholders shown while loading get replaced.
    const el = document.querySelector<HTMLElement>(selector);
    const loading = !el || el.closest('[aria-busy="true"]') || el.querySelector(".skeleton");
    if (loading) return void (++tries < 50 && window.setTimeout(find, 100));
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.remove("is-spotlit");
    void el.offsetWidth;
    el.classList.add("is-spotlit");
    window.setTimeout(() => el.classList.remove("is-spotlit"), 4200);
  };
  find();
}

export function WhatsNew() {
  const updateReady = useNewVersion();
  const [shown, setShown] = useState<Release[]>(() => {
    const seen = localStorage.getItem(SEEN_KEY);
    if (!seen) localStorage.setItem(SEEN_KEY, LATEST.id);
    return unseenReleases(seen);
  });
  const [all, setAll] = useState(false);
  const ref = useRef<HTMLDialogElement>(null);
  const open = shown.length > 0;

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

  return (
    <>
      {updateReady && !open && (
        <div className="update-bar glass" role="status">
          <Icon name="redo" />
          <span>A new version of Cutline is ready</span>
          <Button variant="primary" onClick={() => location.reload()}>Update</Button>
        </div>
      )}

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
                {[...r.changes]
                  .sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind))
                  .map((c, i) => (
                    <li key={i} className="wn-change">
                      <span className={`wn-kind wn-${c.kind}`}>{KIND_LABEL[c.kind]}</span>
                      <span className="wn-text">
                        {c.text}
                        {(c.to || c.spot) && (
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
          <Button variant="primary" size="lg" onClick={close}>Got it</Button>
        </div>
      </dialog>
    </>
  );
}
