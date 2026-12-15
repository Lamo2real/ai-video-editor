import { useEffect, useState } from "react";

export type Route =
  | { name: "home" }
  | { name: "project"; id: string }
  | { name: "stats" }
  | { name: "users" }
  | { name: "settings"; connected?: string; error?: string };

export function parseHash(hash: string): Route {
  const m = hash.match(/^#\/v\/([\w-]+)/);
  if (m) return { name: "project", id: m[1] };
  if (/^#\/stats\b/.test(hash)) return { name: "stats" };
  if (/^#\/users\b/.test(hash)) return { name: "users" };
  if (/^#\/settings\b/.test(hash)) {
    const q = new URLSearchParams(hash.split("?")[1] ?? "");
    return { name: "settings", connected: q.get("connected") ?? undefined, error: q.get("error") ?? undefined };
  }
  return { name: "home" };
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parseHash(location.hash));
  useEffect(() => {
    const on = () => setRoute(parseHash(location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}

export function href(route: Route): string {
  switch (route.name) {
    case "project":
      return `#/v/${route.id}`;
    case "stats":
      return "#/stats";
    case "users":
      return "#/users";
    case "settings":
      return "#/settings";
    default:
      return "#/";
  }
}

export function go(route: Route) {
  location.hash = href(route);
  window.scrollTo(0, 0);
}
