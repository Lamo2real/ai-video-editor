import { useEffect, useState } from "react";
import { Icon } from "./Icon";

type BeforeInstallPromptEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> };

/** True when the app already runs as an installed app (home screen, desktop app or wrapper). */
export function isInstalled() {
  const w = window as Window & { __TAURI__?: unknown; electron?: unknown };
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    window.matchMedia("(display-mode: window-controls-overlay)").matches ||
    (navigator as Navigator & { standalone?: boolean }).standalone === true ||
    Boolean(w.__TAURI__ || w.electron) ||
    /\bCutlineDesktop\b/.test(navigator.userAgent)
  );
}

const isIos = () => /iphone|ipad|ipod/i.test(navigator.userAgent);

export function InstallPrompt() {
  const [event, setEvent] = useState<BeforeInstallPromptEvent | null>(null);
  const [dismissed, setDismissed] = useState(() => localStorage.getItem("cutline.installDismissed") === "1");
  const [showIosHelp, setShowIosHelp] = useState(false);

  useEffect(() => {
    const on = (e: Event) => {
      e.preventDefault();
      setEvent(e as BeforeInstallPromptEvent);
    };
    window.addEventListener("beforeinstallprompt", on);
    return () => window.removeEventListener("beforeinstallprompt", on);
  }, []);

  if (isInstalled() || dismissed || (!event && !isIos())) return null;

  const close = () => {
    localStorage.setItem("cutline.installDismissed", "1");
    setDismissed(true);
  };

  return (
    <aside className="install" aria-label="Install Cutline">
      <Icon name="install" />
      <div className="install-text">
        <strong>Put Cutline on your home screen</strong>
        {showIosHelp ? (
          <span>Tap the Share button in Safari, then choose "Add to Home Screen".</span>
        ) : (
          <span>It opens like a normal app, full screen.</span>
        )}
      </div>
      <button
        className="btn btn-secondary btn-md"
        onClick={async () => {
          if (event) {
            await event.prompt();
            setEvent(null);
            close();
          } else setShowIosHelp(true);
        }}
      >
        Install
      </button>
      <button className="icon-btn" aria-label="Not now" title="Not now" onClick={close}>
        <Icon name="close" />
      </button>
    </aside>
  );
}
