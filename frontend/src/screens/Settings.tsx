import { useEffect, useState } from "react";
import { PLATFORMS, type Connection, type Platform } from "../api/types";
import { useServices, errorMessage } from "../services";
import { Button, Notice } from "../components/ui";
import { PlatformMark } from "../components/PlatformMark";
import { useInstall } from "../components/InstallPrompt";
import { DesktopDownload } from "../components/DesktopDownload";
import { openWhatsNew } from "../components/WhatsNew";
import { ConnectResolve } from "../components/ConnectResolve";
import { useResolve } from "../lib/useResolve";
import { ModelPicker } from "../components/ModelPicker";
import { LATEST } from "../lib/releases";
import { PLATFORM_NAME, shortDate } from "../lib/format";

type Props = { connected?: string; error?: string; onSignOut: () => void };

function statusText(c: Connection) {
  if (c.status === "connected") return c.accountName ? `Connected as ${c.accountName}` : "Connected";
  if (c.status === "needs_setup") return "Not set up yet";
  return "Not connected";
}

export function Settings({ connected, error, onSignOut }: Props) {
  const { api, auth } = useServices();
  const [connections, setConnections] = useState<Connection[] | null>(null);
  const [busy, setBusy] = useState<Platform | null>(null);
  const [problem, setProblem] = useState<string | null>(error ?? null);
  const install = useInstall();
  const resolve = useResolve(10000);

  useEffect(() => {
    api.listConnections().then(setConnections, (e) => setProblem(errorMessage(e)));
  }, [api, connected]);

  // Show the ?error= return value, then clean ?connected=/?error= out of the address.
  useEffect(() => {
    if (error) setProblem(error);
    setBusy(null);
    if (connected || error) history.replaceState(null, "", "#/settings");
  }, [connected, error]);

  async function connect(platform: Platform) {
    setBusy(platform);
    setProblem(null);
    try {
      const { authorizeUrl } = await api.startConnection(platform);
      location.assign(authorizeUrl);
      // A same-page return (hash only) does not reload, so clear the spinner.
      setTimeout(() => setBusy(null), 1500);
    } catch (e) {
      setProblem(errorMessage(e));
      setBusy(null);
    }
  }

  async function disconnect(platform: Platform) {
    setBusy(platform);
    setProblem(null);
    try {
      setConnections(await api.disconnect(platform));
    } catch (e) {
      setProblem(errorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  const justConnected = PLATFORMS.find((p) => p === connected);
  const needsSetup = connections?.some((c) => c.status === "needs_setup");

  return (
    <section className="settings">
      <h1>Settings</h1>

      {justConnected && <Notice tone="info">{PLATFORM_NAME[justConnected]} is connected. You can post there now.</Notice>}
      {problem && <Notice>{problem}</Notice>}

      <ModelPicker />

      <div className="settings-section" id="davinci">
        <div className="section-head">
          <h2>DaVinci Resolve</h2>
          <p className="muted">Your videos are edited here, on your own computer. Connect it once.</p>
        </div>
        <ConnectResolve link={resolve} variant="row" />
      </div>

      <div className="settings-section" id="accounts">
        <div className="section-head">
          <h2>Connected accounts</h2>
          <p className="muted">Connect an account once. After that, Cutline can post your videos there and read how they do.</p>
        </div>

        <ul className="conn-list" aria-busy={connections === null}>
          {(connections ?? PLATFORMS.map((platform) => ({ platform }) as Connection)).map((c) => (
            <li key={c.platform} className="conn-row">
              <PlatformMark platform={c.platform} size={40} />
              <div className="conn-text">
                <strong>{PLATFORM_NAME[c.platform]}</strong>
                {connections === null ? (
                  <span className="skeleton conn-skel" />
                ) : (
                  <span className={`conn-status conn-${c.status}`}>
                    {statusText(c)}
                    {c.status === "connected" && c.connectedAt ? `, since ${shortDate(c.connectedAt)}` : ""}
                  </span>
                )}
                {c.note && <span className="conn-note">{c.note}</span>}
              </div>
              <div className="conn-action">
                {c.status === "connected" && (
                  <Button variant="ghost" busy={busy === c.platform} onClick={() => disconnect(c.platform)}>
                    Disconnect
                  </Button>
                )}
                {c.status === "not_connected" && (
                  <Button variant="secondary" icon="link" busy={busy === c.platform} onClick={() => connect(c.platform)}>
                    Connect
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
        {needsSetup && (
          <p className="muted small">
            "Not set up yet" means the owner of this app still has to add that platform's API keys. Until then the
            Connect button stays hidden. Instagram and Facebook share one login, so connecting one connects both.
          </p>
        )}
      </div>

      <div className="settings-section">
        <div className="section-head">
          <h2>App on your phone or computer</h2>
          {install.installed ? (
            <p className="muted">Cutline is installed on this device.</p>
          ) : (
            <p className="muted">{install.help ?? "Put Cutline on your home screen so it opens like a normal app."}</p>
          )}
        </div>
        {!install.installed && install.canInstall && (
          <div>
            <Button icon="install" onClick={() => void install.install()}>Install app</Button>
          </div>
        )}
        {!install.installed && !install.canInstall && (
          <p className="muted small">
            On iPhone, open this page in Safari and choose "Add to Home Screen". On Android or a computer, use your
            browser menu and choose "Install app".
          </p>
        )}
        <DesktopDownload />
      </div>

      <div className="settings-section" id="whats-new">
        <div className="section-head">
          <h2>What's new</h2>
          <p className="muted">Latest update: {LATEST.title}, {shortDate(LATEST.date)}.</p>
        </div>
        <div>
          <Button icon="news" onClick={openWhatsNew}>See what changed</Button>
        </div>
      </div>

      <div className="settings-section">
        <div className="section-head">
          <h2>Your account</h2>
          {auth.email && <p className="muted">Signed in as {auth.email}</p>}
        </div>
        <div>
          <Button icon="logout" onClick={onSignOut}>Sign out</Button>
        </div>
      </div>
    </section>
  );
}
