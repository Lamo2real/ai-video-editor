import { useState } from "react";
import { useServices } from "./services";
import { useRoute, go } from "./router";
import { AuthScreen } from "./screens/AuthScreen";
import { Home } from "./screens/Home";
import { ProjectFlow } from "./screens/ProjectFlow";
import { InstallPrompt } from "./components/InstallPrompt";
import { IconButton } from "./components/ui";
import { isMock } from "./config";

export function App() {
  const { auth } = useServices();
  const [signedIn, setSignedIn] = useState(auth.isSignedIn());
  const route = useRoute();

  if (!signedIn) return <AuthScreen onSignedIn={() => setSignedIn(true)} />;

  return (
    <div className="shell">
      <header className="topbar">
        <a className="brand" href="#/" onClick={(e) => (e.preventDefault(), go({ name: "home" }))}>
          <svg viewBox="0 0 512 512" width="26" height="26" aria-hidden>
            <rect x="148" y="112" width="216" height="288" rx="28" fill="none" stroke="currentColor" strokeWidth="36" />
            <path d="M104 300 L408 212" stroke="var(--accent)" strokeWidth="44" strokeLinecap="round" />
          </svg>
          <span>Cutline</span>
        </a>
        {isMock && <span className="mock-tag">Demo data</span>}
        <span className="topbar-spacer" />
        <span className="who" title={auth.email ?? ""}>{auth.email}</span>
        <IconButton
          icon="logout"
          label="Sign out"
          onClick={() => {
            auth.signOut();
            setSignedIn(false);
            go({ name: "home" });
          }}
        />
      </header>
      <main className="page">
        {route.name === "home" ? <Home /> : <ProjectFlow key={route.id} id={route.id} />}
      </main>
      <InstallPrompt />
    </div>
  );
}
