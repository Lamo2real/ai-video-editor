import { BrandMark } from "./components/BrandMark";
import { useNoStrayFileDrops } from "./lib/fileDrag";
import { clearAuthLink, parseAuthLink } from "./lib/authLink";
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
import { setActingAs, useActingAs } from "./lib/actingAs";
import { InstallPrompt } from "./components/InstallPrompt";
import { Icon, type IconName } from "./components/Icon";
import { isMock } from "./config";
import { DesktopDownload } from "./components/DesktopDownload";
import { Button } from "./components/ui";

const NAV: {
  route: Route;
  label: string;
  icon: IconName;
  match: Route["name"][];
}[] = [
  {
    route: { name: "home" },
    label: "Videos",
    icon: "film",
    match: ["home", "project"],
  },
  { route: { name: "stats" }, label: "Stats", icon: "chart", match: ["stats"] },
  {
    route: { name: "settings" },
    label: "Settings",
    icon: "sliders",
    match: ["settings"],
  },
];
const USERS_ITEM = {
  route: { name: "users" } as Route,
  label: "Users",
  icon: "users" as IconName,
  match: ["users"] as Route["name"][],
};

function Nav({
  current,
  className,
  owner,
  acting,
}: {
  current: Route["name"];
  className: string;
  owner: boolean;
  acting: boolean;
}) {
  // Settings holds the person's own connected accounts, so it stays out of reach while acting for someone.
  const items = owner
    ? [...NAV.slice(0, 2), USERS_ITEM, ...(acting ? [] : [NAV[2]])]
    : NAV;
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
  const [signedIn, setSignedIn] = useState(() => {
    // An email link for this same person needs nothing more; one for someone else signs this session out.
    const link = parseAuthLink(location.hash);
    if (link && auth.isSignedIn()) {
      if (auth.email?.toLowerCase() === link.email) clearAuthLink();
      else (setActingAs(null), auth.signOut());
    }
    return auth.isSignedIn();
  });
  const [owner, setOwner] = useState(false);
  const route = useRoute();
  const acting = useActingAs();
  useNoStrayFileDrops();

  // An email link opened in a tab where someone else is signed in: sign out so the link can do its job.
  useEffect(() => {
    const on = () => {
      const link = parseAuthLink(location.hash);
      if (!link || !auth.isSignedIn()) return;
      if (auth.email?.toLowerCase() === link.email) return clearAuthLink();
      setActingAs(null);
      auth.signOut();
      setSignedIn(false);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, [auth]);

  useEffect(() => {
    if (!signedIn) return setOwner(false);
    api.getMe().then(
      (me) => {
        setOwner(me.role === "owner");
        if (me.role !== "owner") setActingAs(null);
      },
      () => setOwner(false),
    );
  }, [api, signedIn]);

  if (!signedIn) return <AuthScreen onSignedIn={() => setSignedIn(true)} />;

  const signOut = () => {
    setActingAs(null);
    auth.signOut();
    setSignedIn(false);
    go({ name: "home" });
  };

  const brand = (
    <a
      className="brand"
      href="#/"
      onClick={(e) => (e.preventDefault(), go({ name: "home" }))}
    >
      <BrandMark size={24} />
      <span>Cutline</span>
    </a>
  );

  return (
    <div className="shell">
      <aside className="sidebar glass">
        {brand}
        {isMock && <span className="mock-tag">Demo data</span>}
        <Nav
          current={route.name}
          className="nav-side"
          owner={owner}
          acting={Boolean(acting)}
        />
        <div className="sidebar-foot">
          <DesktopDownload variant="compact" />
        </div>
      </aside>
      <header className="topbar">
        {brand}
        {isMock && <span className="mock-tag">Demo data</span>}
        <span className="topbar-spacer" />
        <Nav
          current={route.name}
          className="nav-top"
          owner={owner}
          acting={Boolean(acting)}
        />
      </header>
      <main
        className="page"
        key={`${acting ?? ""}:${route.name === "project" ? `p-${route.id}` : route.name}`}
      >
        {acting && (
          <div className="acting-bar" role="status">
            <span className="avatar small" aria-hidden>
              {acting.slice(0, 2).toUpperCase()}
            </span>
            <span className="acting-text">
              <strong>You're working on {acting}'s videos</strong>
              <span className="small">
                Everything you change here changes their account. Posting stays
                with them.
              </span>
            </span>
            <Button
              variant="primary"
              onClick={() => (setActingAs(null), go({ name: "users" }))}
            >
              Back to my account
            </Button>
          </div>
        )}
        {route.name === "home" && <Home />}
        {route.name === "project" && (
          <ProjectFlow key={route.id} id={route.id} />
        )}
        {route.name === "stats" && <Stats />}
        {route.name === "users" &&
          (owner ? (
            <Users />
          ) : (
            <p className="muted">Only the owner can manage users.</p>
          ))}
        {route.name === "settings" && acting && (
          <section className="settings">
            <h1>Settings</h1>
            <p className="muted">
              Settings and connected accounts belong to {acting}. Go back to
              your own account to change yours.
            </p>
          </section>
        )}
        {route.name === "settings" && !acting && (
          <Settings
            connected={route.connected}
            error={route.error}
            onSignOut={signOut}
          />
        )}
      </main>
      <Nav
        current={route.name}
        className="nav-bottom glass"
        owner={owner}
        acting={Boolean(acting)}
      />
      <InstallPrompt />
      <WhatsNew owner={owner} />
    </div>
  );
}
