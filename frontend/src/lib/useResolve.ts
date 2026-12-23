import { useCallback, useEffect, useRef, useState } from "react";
import type { ResolveConnection } from "../api/types";
import { errorMessage, useServices } from "../services";

export type ResolveLink = {
  /** Null until the first answer. */
  connection: ResolveConnection | null;
  error: string | null;
  refresh: () => Promise<ResolveConnection | null>;
  /** Puts in an answer the caller already has, such as the one after disconnecting. */
  update: (c: ResolveConnection) => void;
};

/** The connection to DaVinci Resolve, asked for again every `pollMs` (null: only once). */
export function useResolve(pollMs: number | null, enabled = true): ResolveLink {
  const { api } = useServices();
  const [connection, setConnection] = useState<ResolveConnection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const asked = useRef(0);
  const applied = useRef(0);

  const update = useCallback((c: ResolveConnection) => {
    applied.current = ++asked.current;
    setConnection(c);
    setError(null);
  }, []);

  const refresh = useCallback(async () => {
    const mine = ++asked.current;
    try {
      const c = await api.getResolve();
      // A newer answer already came in: an older one must not bring back what is gone.
      if (mine > applied.current) {
        applied.current = mine;
        setConnection(c);
        setError(null);
      }
      return c;
    } catch (e) {
      if (mine > applied.current) setError(errorMessage(e));
      return null;
    }
  }, [api]);

  useEffect(() => {
    if (enabled) void refresh();
  }, [enabled, refresh]);

  useEffect(() => {
    if (!enabled || pollMs === null) return;
    const t = setInterval(() => document.visibilityState === "visible" && void refresh(), pollMs);
    return () => clearInterval(t);
  }, [enabled, pollMs, refresh]);

  return { connection, error, refresh, update };
}
