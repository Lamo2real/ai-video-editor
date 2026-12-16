import { useEffect, useState, type FormEvent } from "react";
import type { AppUser } from "../api/types";
import { useServices, errorMessage } from "../services";
import { Button, Field, Notice } from "../components/ui";
import { shortDate } from "../lib/format";
import { setActingAs } from "../lib/actingAs";
import { go } from "../router";

const STATUS_TEXT: Record<AppUser["status"], string> = {
  active: "Active",
  invited: "Invited, not signed up yet",
  disabled: "Turned off",
};

function initials(email: string) {
  const name = email.split("@")[0].split(/[._-]+/).filter(Boolean);
  return ((name[0]?.[0] ?? "") + (name[1]?.[0] ?? "")).toUpperCase() || "?";
}

export function Users() {
  const { api } = useServices();
  const [users, setUsers] = useState<AppUser[] | null>(null);
  const [email, setEmail] = useState("");
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  useEffect(() => {
    api.listUsers().then(setUsers, (e) => setProblem(errorMessage(e)));
  }, [api]);

  const replace = (u: AppUser) => setUsers((list) => (list ?? []).map((x) => (x.email === u.email ? u : x)));

  async function add(e: FormEvent) {
    e.preventDefault();
    setAdding(true);
    setProblem(null);
    setDone(null);
    try {
      const u = await api.addUser(email);
      setUsers((list) => [...(list ?? []), u]);
      setDone(`${u.email} can now sign up. Send them this link: ${location.origin}`);
      setEmail("");
    } catch (err) {
      setProblem(errorMessage(err));
    } finally {
      setAdding(false);
    }
  }

  async function toggle(u: AppUser) {
    setBusy(u.email);
    setProblem(null);
    setDone(null);
    try {
      replace(await api.setUserEnabled(u.email, u.status === "disabled"));
    } catch (err) {
      setProblem(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function remove(u: AppUser) {
    setBusy(u.email);
    setProblem(null);
    setDone(null);
    try {
      await api.removeUser(u.email);
      setUsers((list) => (list ?? []).filter((x) => x.email !== u.email));
      setDone(`${u.email} was removed.`);
    } catch (err) {
      setProblem(errorMessage(err));
    } finally {
      setBusy(null);
      setConfirming(null);
    }
  }

  return (
    <section className="settings">
      <h1>Users</h1>

      {done && <Notice tone="info">{done}</Notice>}
      {problem && <Notice>{problem}</Notice>}

      <div className="settings-section">
        <div className="section-head">
          <h2>Add a person</h2>
          <p className="muted">Only people on this list can sign up. Each person sees only their own videos, accounts and stats. You can open anyone's videos to change, remake or delete them.</p>
        </div>
        <form className="user-add" onSubmit={add}>
          <Field label="Their email">
            <input type="email" inputMode="email" autoComplete="off" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
          <Button variant="primary" icon="plus" type="submit" busy={adding} disabled={!email.trim()}>
            Add
          </Button>
        </form>
      </div>

      <div className="settings-section" id="people">
        <div className="section-head">
          <h2>People</h2>
          {users && <p className="muted">{users.length === 1 ? "Only you so far." : `${users.length} people, you included.`}</p>}
        </div>
        <ul className="conn-list" aria-busy={users === null}>
          {users === null && (
            <li className="conn-row">
              <span className="skeleton conn-skel wide" />
            </li>
          )}
          {users?.map((u) => (
            <li key={u.email} className="conn-row">
              <span className="avatar" aria-hidden>{initials(u.email)}</span>
              <div className="conn-text">
                <strong className="user-email">{u.email}</strong>
                <span className={`conn-status user-${u.status}`}>
                  {u.role === "owner" ? "Owner, that's you" : STATUS_TEXT[u.status]}
                  {u.since && u.role !== "owner" ? `, since ${shortDate(u.since)}` : ""}
                </span>
              </div>
              {u.role !== "owner" && (
                <div className="conn-action user-actions">
                  {confirming === u.email ? (
                    <>
                      <Button variant="danger" busy={busy === u.email} onClick={() => remove(u)}>
                        Remove and delete their videos
                      </Button>
                      <Button variant="ghost" onClick={() => setConfirming(null)}>Cancel</Button>
                    </>
                  ) : (
                    <>
                      {u.status !== "invited" && (
                        <Button icon="film" onClick={() => (setActingAs(u.email), go({ name: "home" }))}>
                          Open videos
                        </Button>
                      )}
                      {u.status !== "invited" && (
                        <Button variant="ghost" busy={busy === u.email} onClick={() => toggle(u)}>
                          {u.status === "disabled" ? "Turn on" : "Turn off"}
                        </Button>
                      )}
                      <Button variant="ghost" icon="trash" disabled={busy === u.email} onClick={() => setConfirming(u.email)}>
                        Remove
                      </Button>
                    </>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
        <p className="muted small">
          Turn off blocks sign-in but keeps their videos. Remove deletes the account and everything in it, and cannot be undone.
        </p>
      </div>
    </section>
  );
}
