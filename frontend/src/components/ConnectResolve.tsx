import { useEffect, useRef, useState } from "react";
import type { ComputerOs, PairCode } from "../api/types";
import resolveLogo from "../assets/logos/davinci-resolve.svg";
import { useServices, errorMessage } from "../services";
import { shortDate } from "../lib/format";
import { isLinked } from "../lib/steps";
import {
  deviceKind, hasHelper, helperPair, helperStatus, justPaired, pairCommand, resolveNote, resolveStatus,
} from "../lib/resolve";
import type { ResolveLink } from "../lib/useResolve";
import { DesktopDownload } from "./DesktopDownload";
import { Icon } from "./Icon";
import { Button, Notice } from "./ui";

export const PANEL_POLL_MS = 3000;
/** How long the desktop app may take to show up as connected after it accepted the code. */
const HELPER_WAIT_MS = 30000;

type Props = {
  link: ResolveLink;
  /** "row": a line in Settings that opens. "step": the video flow, open until connected. */
  variant: "row" | "step";
};

/** The connection to DaVinci Resolve: its status, and everything needed to connect or disconnect. */
export function ConnectResolve({ link, variant }: Props) {
  const { api } = useServices();
  const { connection, error, refresh, update } = link;
  const [asked, setAsked] = useState(false); // the person pressed Connect
  const [autoStart, setAutoStart] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [fresh, setFresh] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const news = useRef<HTMLDivElement>(null);

  const linked = isLinked(connection);
  const open = connection !== null && (asked || (variant === "step" && !linked));

  // The computer answers on its own time: keep asking while the instructions are on screen.
  useEffect(() => {
    if (!open) return;
    const t = setInterval(() => void refresh(), PANEL_POLL_MS);
    return () => clearInterval(t);
  }, [open, refresh]);

  const before = useRef(connection);
  useEffect(() => {
    if (justPaired(before.current, connection)) {
      setFresh(true);
      setAsked(false);
      setProblem(null);
    } else if (!isLinked(connection)) setFresh(false);
    before.current = connection;
  }, [connection]);

  // The button with the focus is gone now: move on to the good news.
  useEffect(() => {
    if (fresh && (!document.activeElement || document.activeElement === document.body)) news.current?.focus();
  }, [fresh]);

  function connect() {
    setAsked(true);
    setFresh(false);
    setAutoStart(hasHelper());
    setTimeout(() => panel.current?.focus());
  }

  async function disconnect() {
    setBusy(true);
    setProblem(null);
    try {
      update(await api.disconnectResolve());
      setAsked(false);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const note = connection && resolveNote(connection);
  return (
    <div className="resolve">
      {problem && <Notice>{problem}</Notice>}
      {error && !connection && (
        <Notice>
          {error} <button type="button" className="link" onClick={() => void refresh()}>Try again</button>
        </Notice>
      )}
      {fresh && connection && (
        <div ref={news} tabIndex={-1} className="notice notice-info resolve-news" role="status">
          <span className="check-morph"><Icon name="check" /></span>
          <div>
            {connection.status === "connected"
              ? `DaVinci Resolve is connected. Your videos are now edited on ${connection.machine ?? "your computer"}.`
              : `${connection.machine ?? "Your computer"} is connected. One more thing to do is below.`}
          </div>
        </div>
      )}

      <div className="conn-list" aria-busy={connection === null}>
        <div className="conn-row">
          <img className="pmark" src={resolveLogo} width={40} height={40} alt="" />
          <div className="conn-text">
            <strong>DaVinci Resolve</strong>
            {connection === null ? (
              error ? <span className="conn-status">Not known right now</span> : <span className="skeleton conn-skel" />
            ) : (
              <span className={`conn-status conn-${connection.status}`} role="status">
                <span>
                  {resolveStatus(connection)}
                  {connection.status === "connected" && connection.connectedAt ? `, since ${shortDate(connection.connectedAt)}` : ""}
                </span>
              </span>
            )}
            {note && <span className={`conn-note ${connection?.status === "needs_attention" || connection?.status === "offline" ? "is-warn" : ""}`}>{note}</span>}
          </div>
          <div className="conn-action">
            {connection?.status === "offline" && !asked && (
              <Button icon="link" onClick={connect}>Connect again</Button>
            )}
            {linked && !asked && (
              <Button variant="ghost" busy={busy} onClick={disconnect}>Disconnect</Button>
            )}
            {!linked && connection && !open && (
              <Button icon="link" onClick={connect}>Connect</Button>
            )}
            {open && variant === "row" && (
              <Button variant="ghost" onClick={() => setAsked(false)}>Close</Button>
            )}
          </div>
        </div>
        {open && (
          <div ref={panel} tabIndex={-1} className="link-panel" role="group" aria-label="Connect DaVinci Resolve">
            <Instructions refresh={refresh} autoStart={autoStart} />
          </div>
        )}
      </div>
    </div>
  );
}

function Instructions({ refresh, autoStart }: { refresh: ResolveLink["refresh"]; autoStart: boolean }) {
  const device = deviceKind(navigator.userAgent, navigator.maxTouchPoints);
  return (
    <>
      {hasHelper() ? (
        <HelperConnect refresh={refresh} autoStart={autoStart} />
      ) : device === "phone" ? (
        <p>
          You connect from the computer that has DaVinci Resolve Studio. Open Cutline there, go to Settings and press
          Connect. This page shows it as soon as it is done, and you can use Cutline on your phone after that.
        </p>
      ) : (
        <BrowserConnect device={device} />
      )}
      <div className="link-needs">
        <h3>What you need</h3>
        <ul className="facts">
          <li>
            <span><strong>DaVinci Resolve Studio</strong>, the paid edition. Other apps can't control the free one.</span>
          </li>
          <li>
            <span>
              One setting in DaVinci Resolve: <strong>Preferences &gt; System &gt; General</strong>, then set{" "}
              <strong>External scripting using</strong> to <strong>Local</strong>.
            </span>
          </li>
        </ul>
      </div>
    </>
  );
}

/** Inside the desktop app one press does it all. */
function HelperConnect({ refresh, autoStart }: { refresh: ResolveLink["refresh"]; autoStart: boolean }) {
  const { api } = useServices();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const started = useRef(false);
  const waiting = useRef(0);

  async function connect() {
    setBusy(true);
    setProblem(null);
    window.clearTimeout(waiting.current);
    try {
      const status = await helperStatus();
      if (status && !status.python) {
        throw new Error("This computer needs Python 3.9 or newer to talk to DaVinci Resolve. Install it from python.org, then press Connect again.");
      }
      const { code } = await api.pairResolve();
      await helperPair(code);
      // Connected closes this panel. If that takes too long, let the person try again.
      waiting.current = window.setTimeout(() => {
        setBusy(false);
        setProblem("Your computer didn't answer in time. Press Connect to try again.");
      }, HELPER_WAIT_MS);
      void refresh();
    } catch (e) {
      setProblem(errorMessage(e));
      setBusy(false);
    }
  }

  useEffect(() => {
    if (autoStart && !started.current) void connect();
    started.current = true;
  }, []);
  useEffect(() => () => window.clearTimeout(waiting.current), []);

  return (
    <div className="link-option">
      <p>Cutline connects to DaVinci Resolve on this computer. Keep this app open while a video is being made.</p>
      {problem && <Notice>{problem}</Notice>}
      {problem && /too old/.test(problem) && <DesktopDownload always />}
      <div>
        <Button variant="primary" size="lg" icon="link" busy={busy} onClick={connect}>
          {busy ? "Connecting" : "Connect"}
        </Button>
      </div>
    </div>
  );
}

function BrowserConnect({ device }: { device: ComputerOs }) {
  const [command, setCommand] = useState(false);
  return (
    <ol className="link-steps">
      <li>
        <span className="step-dot" aria-hidden>1</span>
        <div className="link-option">
          <p>
            <strong>Get the desktop app</strong> on the computer that has DaVinci Resolve Studio. Open it, sign in and
            press Connect there.
          </p>
          <DesktopDownload always />
        </div>
      </li>
      <li>
        <span className="step-dot" aria-hidden>2</span>
        <div className="link-option">
          <p>
            Rather not install it?{" "}
            <button type="button" className="link" aria-expanded={command} onClick={() => setCommand(!command)}>
              Connect with a command
            </button>
          </p>
          {command && <CommandConnect device={device} />}
        </div>
      </li>
    </ol>
  );
}

function CommandConnect({ device }: { device: ComputerOs }) {
  const { api } = useServices();
  const [os, setOs] = useState<"mac" | "windows">(device === "windows" ? "windows" : "mac");
  const [pair, setPair] = useState<PairCode | null>(null);
  const [expired, setExpired] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [byHand, setByHand] = useState(false);
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLElement>(null);
  const asked = useRef(false);

  async function newCode() {
    setBusy(true);
    setProblem(null);
    setCopied(false);
    try {
      setPair(await api.pairResolve());
      setExpired(false);
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (!asked.current) void newCode();
    asked.current = true;
  }, []);

  useEffect(() => {
    if (!pair) return;
    const t = setTimeout(() => setExpired(true), Math.max(0, new Date(pair.expiresAt).getTime() - Date.now()));
    return () => clearTimeout(t);
  }, [pair]);

  useEffect(() => {
    if (!copied) return;
    const t = setTimeout(() => setCopied(false), 2400);
    return () => clearTimeout(t);
  }, [copied]);

  if (problem || expired || !pair) {
    return (
      <div className="link-option" aria-live="polite">
        {problem && <Notice>{problem}</Notice>}
        {expired && !problem && <p className="muted">That code ran out. Get a new one and run the new command.</p>}
        {problem || expired ? (
          <div><Button icon="redo" busy={busy} onClick={newCode}>Get a new code</Button></div>
        ) : (
          <span className="skeleton conn-skel wide" />
        )}
      </div>
    );
  }

  const line = pairCommand(os, location.origin, pair.code);
  async function copy() {
    try {
      await navigator.clipboard.writeText(line);
      setCopied(true);
    } catch {
      // No clipboard access: select the text so one shortcut copies it.
      if (box.current) getSelection()?.selectAllChildren(box.current);
      setByHand(true);
    }
  }

  return (
    <div className="link-option">
      <div className="segmented" role="group" aria-label="Computer with DaVinci Resolve">
        <button type="button" aria-pressed={os === "mac"} onClick={() => setOs("mac")}>Mac or Linux</button>
        <button type="button" aria-pressed={os === "windows"} onClick={() => setOs("windows")}>Windows</button>
      </div>
      <p>Paste this in {os === "windows" ? "PowerShell" : "Terminal"} on the computer with DaVinci Resolve and press Enter. It needs Python 3.9 or newer.</p>
      <code ref={box} className="command">{line}</code>
      {byHand && !copied && <p className="muted small" role="status">The command is selected. Copy it with your keyboard or menu.</p>}
      <div className="command-foot">
        <Button icon="copy" done={copied} onClick={copy}>{copied ? "Copied" : "Copy"}</Button>
        <span className="muted small" role="status">
          <span className="spinner" aria-hidden /> Waiting for your computer. The code works until{" "}
          {new Date(pair.expiresAt).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.
        </span>
      </div>
    </div>
  );
}
