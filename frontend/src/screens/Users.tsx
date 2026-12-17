import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import type { AppUser } from "../api/types";
import { useServices, errorMessage } from "../services";
import { Button, Field, IconButton, Notice } from "../components/ui";
import { Icon } from "../components/Icon";
import { shortDate } from "../lib/format";
import { setActingAs } from "../lib/actingAs";
import { go } from "../router";

const STATUS_TEXT: Record<AppUser["status"], string> = {
  active: "Active",
  invited: "Invite sent",
  expired: "Invite ran out",
  disabled: "Turned off",
};

function initials(u: AppUser) {
  const words = (u.name || u.email.split("@")[0])
    .split(/[\s._-]+/)
    .filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
}

const firstName = (u: AppUser) => (u.name || u.email).split(" ")[0];

function statusLine(u: AppUser) {
  if (u.role === "owner") return "Owner, that's you";
  if (!u.emailed) return "Added, invite not sent yet";
  const since = u.since ? shortDate(u.since) : "";
  if (u.status === "invited")
    return since ? `Invite sent ${since}` : STATUS_TEXT.invited;
  if (u.status === "active")
    return since ? `Active since ${since}` : STATUS_TEXT.active;
  return STATUS_TEXT[u.status];
}

/** A small menu behind a "More" button: closes on outside click and on Escape, arrows move between items. */
function MoreMenu({
  label,
  children,
}: {
  label: string;
  children: (close: () => void) => React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) =>
      !box.current?.contains(e.target as Node) && setOpen(false);
    document.addEventListener("pointerdown", away);
    box.current?.querySelector<HTMLButtonElement>("[role=menuitem]")?.focus();
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      setOpen(false);
      box.current?.querySelector<HTMLButtonElement>(".more-btn")?.focus();
    }
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const items = [
      ...(box.current?.querySelectorAll<HTMLButtonElement>("[role=menuitem]") ??
        []),
    ];
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    items[
      (i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length
    ]?.focus();
  };
  return (
    <div className="more" ref={box} onKeyDown={keys}>
      <IconButton
        icon="dots"
        label={label}
        className="icon-btn more-btn"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      />
      {open && (
        <div className="more-menu" role="menu">
          {children(() => setOpen(false))}
        </div>
      )}
    </div>
  );
}

export function Users() {
  const { api } = useServices();
  const [users, setUsers] = useState<AppUser[] | null>(null);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const nameInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.listUsers().then(setUsers, (e) => setProblem(errorMessage(e)));
  }, [api]);

  const replace = (u: AppUser) =>
    setUsers((list) => (list ?? []).map((x) => (x.email === u.email ? u : x)));

  async function run(u: AppUser, work: () => Promise<void>) {
    setBusy(u.email);
    setProblem(null);
    setDone(null);
    try {
      await work();
    } catch (err) {
      setProblem(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    setAdding(true);
    setProblem(null);
    setDone(null);
    try {
      const u = await api.addUser(email, name);
      setUsers((list) => [...(list ?? []), u]);
      setDone(
        `Invite sent to ${u.email}. ${firstName(u)} gets an email with a button that signs them in. It works for 7 days.`,
      );
      setEmail("");
      setName("");
      nameInput.current?.focus();
    } catch (err) {
      setProblem(errorMessage(err));
    } finally {
      setAdding(false);
    }
  }

  const resend = (u: AppUser) =>
    run(u, async () => {
      replace(await api.resendInvite(u.email));
      setDone(`A new invite is on its way to ${u.email}.`);
    });

  const toggle = (u: AppUser) =>
    run(u, async () =>
      replace(await api.setUserEnabled(u.email, u.status === "disabled")),
    );

  const remove = (u: AppUser) =>
    run(u, async () => {
      await api.removeUser(u.email);
      setUsers((list) => (list ?? []).filter((x) => x.email !== u.email));
      setDone(`${u.name || u.email} was removed.`);
      setConfirming(null);
    });

  const startRename = (u: AppUser) => {
    setRenaming(u.email);
    setDraft(u.name ?? "");
    setConfirming(null);
  };

  const saveRename = (u: AppUser) =>
    run(u, async () => {
      if (draft.trim() !== (u.name ?? ""))
        replace(await api.renameUser(u.email, draft));
      setRenaming(null);
    });

  return (
    <section className="settings">
      <h1>Users</h1>

      {done && <Notice tone="info">{done}</Notice>}
      {problem && <Notice>{problem}</Notice>}

      <div className="settings-section">
        <div className="section-head">
          <h2>Invite someone</h2>
          <p className="muted">
            They get an email with one button. It signs them in, they choose a
            password, and they're ready. Each person sees only their own videos.
          </p>
        </div>
        <form className="user-add" onSubmit={add}>
          <Field label="Their name">
            <input
              ref={nameInput}
              autoComplete="off"
              required
              maxLength={60}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field label="Their email">
            <input
              type="email"
              inputMode="email"
              autoComplete="off"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Button
            variant="primary"
            icon="send"
            type="submit"
            busy={adding}
            disabled={!email.trim() || !name.trim()}
          >
            Send invite
          </Button>
        </form>
      </div>

      <div className="settings-section" id="people">
        <div className="section-head">
          <h2>People</h2>
          {users && (
            <p className="muted">
              {users.length === 1
                ? "Only you so far."
                : `${users.length} people, you included.`}
            </p>
          )}
        </div>
        <ul className="conn-list people-list" aria-busy={users === null}>
          {users === null && (
            <li className="conn-row">
              <span className="skeleton conn-skel wide" />
            </li>
          )}
          {users?.map((u) => {
            const waiting = u.status === "invited" || u.status === "expired";
            const isBusy = busy === u.email;
            return (
              <li
                key={u.email}
                className={`conn-row person ${u.status === "disabled" ? "is-off" : ""}`}
              >
                <span className="avatar" aria-hidden>
                  {initials(u)}
                </span>

                {renaming === u.email ? (
                  <form
                    className="rename"
                    onSubmit={(e) => {
                      e.preventDefault();
                      void saveRename(u);
                    }}
                    onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                  >
                    <input
                      aria-label={`New name for ${u.email}`}
                      autoFocus
                      maxLength={60}
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                    />
                    <Button
                      type="submit"
                      variant="primary"
                      busy={isBusy}
                      disabled={!draft.trim()}
                    >
                      Save
                    </Button>
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setRenaming(null)}
                    >
                      Cancel
                    </Button>
                  </form>
                ) : (
                  <div className="conn-text">
                    <strong className="person-name">{u.name || u.email}</strong>
                    {u.name && (
                      <span className="person-email muted">{u.email}</span>
                    )}
                    <span
                      className={`conn-status user-${u.emailed ? u.status : "invited"}`}
                    >
                      {statusLine(u)}
                    </span>
                  </div>
                )}

                {renaming !== u.email && (
                  <div className="conn-action user-actions">
                    {confirming === u.email ? (
                      <>
                        <Button
                          variant="danger"
                          busy={isBusy}
                          onClick={() => remove(u)}
                        >
                          Remove and delete their videos
                        </Button>
                        <Button
                          variant="ghost"
                          onClick={() => setConfirming(null)}
                        >
                          Cancel
                        </Button>
                      </>
                    ) : (
                      <>
                        {u.role !== "owner" && waiting && (
                          <Button
                            variant={
                              u.status === "expired" || !u.emailed
                                ? "primary"
                                : "secondary"
                            }
                            icon="send"
                            busy={isBusy}
                            onClick={() => resend(u)}
                          >
                            {u.emailed ? "Send again" : "Send invite"}
                          </Button>
                        )}
                        {u.role !== "owner" && !waiting && (
                          <Button
                            icon="film"
                            onClick={() => (
                              setActingAs(u.email),
                              go({ name: "home" })
                            )}
                          >
                            Open videos
                          </Button>
                        )}
                        <MoreMenu label={`More for ${u.name || u.email}`}>
                          {(close) => (
                            <>
                              <button
                                type="button"
                                role="menuitem"
                                onClick={() => (close(), startRename(u))}
                              >
                                <Icon name="edit" size={18} /> Rename
                              </button>
                              {u.role !== "owner" && !waiting && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  onClick={() => (close(), void toggle(u))}
                                >
                                  <Icon
                                    name={
                                      u.status === "disabled"
                                        ? "check"
                                        : "pause"
                                    }
                                    size={18}
                                  />
                                  {u.status === "disabled"
                                    ? "Turn on"
                                    : "Turn off"}
                                </button>
                              )}
                              {u.role !== "owner" && (
                                <button
                                  type="button"
                                  role="menuitem"
                                  className="is-danger"
                                  onClick={() => (
                                    close(),
                                    setConfirming(u.email)
                                  )}
                                >
                                  <Icon name="trash" size={18} /> Remove
                                </button>
                              )}
                            </>
                          )}
                        </MoreMenu>
                      </>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
        <p className="muted small">
          Turn off blocks sign-in but keeps their videos. Remove deletes the
          account and everything in it, and can't be undone.
        </p>
      </div>
    </section>
  );
}
