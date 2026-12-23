import type { Edl } from "../api/types";

export const sameEdl = (a: Edl | null, b: Edl | null) => a === b || JSON.stringify(a) === JSON.stringify(b);

/**
 * The edit on the server changed. Untouched local work follows it; hand edits that are not saved stay.
 * `base` is the server's edit the draft started from.
 */
export function followServer(draft: Edl | null, base: Edl | null, server: Edl | null): Edl | null {
  if (!sameEdl(draft, base)) return draft;
  return server ? structuredClone(server) : null;
}

/** Enter sends, Shift+Enter makes a new line. Enter that finishes a composed character does neither. */
export const isSendKey = (e: { key: string; shiftKey: boolean; isComposing?: boolean }) =>
  e.key === "Enter" && !e.shiftKey && !e.isComposing;
