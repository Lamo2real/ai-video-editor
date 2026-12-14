import { useEffect, useState } from "react";

export type Route = { name: "home" } | { name: "project"; id: string };

export function parseHash(hash: string): Route {
  const m = hash.match(/^#\/v\/([\w-]+)/);
  return m ? { name: "project", id: m[1] } : { name: "home" };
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

export function go(route: Route) {
  location.hash = route.name === "project" ? `#/v/${route.id}` : "#/";
  window.scrollTo(0, 0);
}
