import { useEffect, useState } from "react";

/**
 * Whose videos the owner is working on. Null means their own. Kept per browser tab, so a new tab
 * or a restart always opens the owner's own account.
 */
const KEY = "cutline.actingAs";
const listeners = new Set<() => void>();

export function actingAs(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function setActingAs(email: string | null) {
  if (email) sessionStorage.setItem(KEY, email.toLowerCase());
  else sessionStorage.removeItem(KEY);
  listeners.forEach((l) => l());
}

export function useActingAs(): string | null {
  const [who, setWho] = useState(actingAs);
  useEffect(() => {
    const on = () => setWho(actingAs());
    listeners.add(on);
    return () => void listeners.delete(on);
  }, []);
  return who;
}

/** Request header the API reads; only the owner's requests may carry it. */
export const ACT_AS_HEADER = "X-Cutline-As";
