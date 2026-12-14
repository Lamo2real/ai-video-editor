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
const IOS_HELP = 'Tap the Share button in Safari, then choose "Add to Home Screen".';

// The browser fires this once, early; keep it for whichever screen offers the install.
let savedEvent: BeforeInstallPromptEvent | null = null;
const listeners = new Set<() => void>();
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault();
  savedEvent = e as BeforeInstallPromptEvent;
  listeners.forEach((l) => l());
});

/** Shared install state: whether the browser can install, and the action that does it. */
export function useInstall() {
  const [event, setEvent] = useState<BeforeInstallPromptEvent | null>(savedEvent);
  const [showIosHelp, setShowIosHelp] = useState(false);
  useEffect(() => {
    const on = () => setEvent(savedEvent);
    listeners.add(on);
    return () => void listeners.delete(on);
  }, []);
  const installed = isInstalled();
  return {
    installed,
    canInstall: !installed && (Boolean(event) || isIos()),
    help: showIosHelp ? IOS_HELP : null,
    async install() {
      if (event) {
        await event.prompt();
        savedEvent = null;
        setEvent(null);
        return true;
      }
      setShowIosHelp(true);
      return false;
    },
  };
}

export function InstallPrompt() {
  const { canInstall, help, install } = useInstall();
  const [dismissed, setDismissed] = useState(() => localStorage.getItem("cutline.installDismissed") === "1");

  if (!canInstall || dismissed) return null;

  const close = () => {
    localStorage.setItem("cutline.installDismissed", "1");
    setDismissed(true);
  };

  return (
    <aside className="install" aria-label="Install Cutline">
      <Icon name="install" />
      <div className="install-text">
        <strong>Put Cutline on your home screen</strong>
        <span>{help ?? "It opens like a normal app, full screen."}</span>
      </div>
      <button
        className="btn btn-secondary btn-md"
        onClick={async () => {
          if (await install()) close();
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
