import { useEffect, useState } from "react";
import { useServices } from "./services";
import { useRoute, go, href, type Route } from "./router";
import { AuthScreen } from "./screens/AuthScreen";
import { Home } from "./screens/Home";
import { ProjectFlow } from "./screens/ProjectFlow";
import { Settings } from "./screens/Settings";
import { Stats } from "./screens/Stats";
import { Users } from "./screens/Users";
import { WhatsNew } from "./components/WhatsNew";
import { InstallPrompt } from "./components/InstallPrompt";
import { Icon, type IconName } from "./components/Icon";
import { isMock } from "./config";
import { DesktopDownload } from "./components/DesktopDownload";

const NAV: { route: Route; label: string; icon: IconName; match: Route["name"][] }[] = [
  { route: { name: "home" }, label: "Videos", icon: "film", match: ["home", "project"] },
  { route: { name: "stats" }, label: "Stats", icon: "chart", match: ["stats"] },
  { route: { name: "settings" }, label: "Settings", icon: "sliders", match: ["settings"] },
];
const USERS_ITEM = { route: { name: "users" } as Route, label: "Users", icon: "users" as IconName, match: ["users"] as Route["name"][] };

function Nav({ current, className, owner }: { current: Route["name"]; className: string; owner: boolean }) {
  const items = owner ? [...NAV.slice(0, 2), USERS_ITEM, NAV[2]] : NAV;
  return (
    <nav className={className} aria-label="Main">
      {items.map((item) => {
        const active = item.match.includes(current);
        return (
          <a
            key={item.label}
            href={href(item.route)}
            aria-current={active ? "page" : undefined}
            className={`nav-item ${active ? "is-active" : ""}`}
            onClick={(e) => {
              e.preventDefault();
              go(item.route);
            }}
          >
            <Icon name={item.icon} size={20} />
            <span>{item.label}</span>
          </a>
        );
      })}
    </nav>
  );
}

export function App() {
  const { api, auth } = useServices();
  const [signedIn, setSignedIn] = useState(auth.isSignedIn());
  const [owner, setOwner] = useState(false);
  const route = useRoute();

  useEffect(() => {
    if (!signedIn) return setOwner(false);
    api.getMe().then((me) => setOwner(me.role === "owner"), () => setOwner(false));
  }, [api, signedIn]);

  if (!signedIn) return <AuthScreen onSignedIn={() => setSignedIn(true)} />;

  const signOut = () => {
    auth.signOut();
    setSignedIn(false);
    go({ name: "home" });
  };

  const brand = (
    <a className="brand" href="#/" onClick={(e) => (e.preventDefault(), go({ name: "home" }))}>
      <svg viewBox="0 0 512 512" width="26" height="26" aria-hidden>
        <rect x="148" y="112" width="216" height="288" rx="56" fill="none" stroke="currentColor" strokeWidth="32" />
        <path d="M104 300 L408 212" stroke="var(--accent)" strokeWidth="36" strokeLinecap="round" />
      </svg>
      <span>Cutline</span>
    </a>
  );

  return (
    <div className="shell">
      <aside className="sidebar glass">
        {brand}
        {isMock && <span className="mock-tag">Demo data</span>}
        <Nav current={route.name} className="nav-side" owner={owner} />
        <div className="sidebar-foot">
          <DesktopDownload variant="compact" />
        </div>
      </aside>
      <header className="topbar">
        {brand}
        {isMock && <span className="mock-tag">Demo data</span>}
        <span className="topbar-spacer" />
        <Nav current={route.name} className="nav-top" owner={owner} />
      </header>
      <main className="page" key={route.name === "project" ? `p-${route.id}` : route.name}>
        {route.name === "home" && <Home />}
        {route.name === "project" && <ProjectFlow key={route.id} id={route.id} />}
        {route.name === "stats" && <Stats />}
        {route.name === "users" && (owner ? <Users /> : <p className="muted">Only the owner can manage users.</p>)}
        {route.name === "settings" && <Settings connected={route.connected} error={route.error} onSignOut={signOut} />}
      </main>
      <Nav current={route.name} className="nav-bottom glass" owner={owner} />
      <InstallPrompt />
      <WhatsNew />
    </div>
  );
}
