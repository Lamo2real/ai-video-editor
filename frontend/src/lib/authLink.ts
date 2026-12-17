/** Links in Cutline's emails (backend emails.py):
 *  #/welcome?email=..&name=..&code=..  the invite: choose a password and you are in.
 *  #/reset?email=..&code=..            forgot password: choose a new one. */
export type AuthLink =
  | { kind: "welcome"; email: string; name: string; code: string }
  | { kind: "reset"; email: string; code: string };

export function parseAuthLink(hash: string): AuthLink | null {
  const m = hash.match(/^#\/(welcome|reset)\?(.*)$/);
  if (!m) return null;
  const q = new URLSearchParams(m[2]);
  const email = (q.get("email") ?? "").trim().toLowerCase();
  // The code is letters and digits (invite) or digits (reset). Anything else is a broken link.
  const code = (q.get("code") ?? "").trim();
  if (!email || !/^[A-Za-z0-9]{4,64}$/.test(code)) return null;
  return m[1] === "welcome"
    ? { kind: "welcome", email, name: (q.get("name") ?? "").trim(), code }
    : { kind: "reset", email, code };
}

/** Takes the link out of the address bar, so the one-time code does not linger in history. */
export function clearAuthLink() {
  history.replaceState(null, "", `${location.pathname}${location.search}#/`);
}
