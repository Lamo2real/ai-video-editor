import type { ComputerOs, ResolveConnection } from "../api/types";
import { isLinked } from "./steps";

/** The kind of device this page is open on. Resolve only runs on computers. */
export function deviceKind(ua: string, touchPoints = 0): ComputerOs | "phone" {
  if (/Android|iPhone|iPad|iPod|Mobile/i.test(ua)) return "phone";
  if (/Macintosh|Mac OS X/i.test(ua)) return touchPoints > 1 ? "phone" : "mac"; // iPads report as Mac with touch
  return /Windows/i.test(ua) ? "windows" : "linux";
}

/** The one line that downloads the helper and connects this computer. */
export function pairCommand(os: ComputerOs, origin: string, code: string): string {
  const url = `${origin.replace(/\/+$/, "")}/cutline-link.pyz`;
  return os === "windows"
    ? `curl.exe -fsSo cutline-link.pyz ${url}; py -3 cutline-link.pyz pair ${code}`
    : `curl -fsSo cutline-link.pyz ${url} && python3 cutline-link.pyz pair ${code}`;
}

/** True when a computer was connected between these two answers. */
export function justPaired(before: ResolveConnection | null, after: ResolveConnection | null): boolean {
  if (!before || !after || !isLinked(after)) return false;
  return !isLinked(before) || before.connectedAt !== after.connectedAt;
}

export function resolveStatus(c: ResolveConnection): string {
  switch (c.status) {
    case "connected":
      return c.machine ? `Connected to ${c.machine}` : "Connected";
    case "offline":
      return c.machine ? `${c.machine} is offline` : "Your computer is offline";
    case "needs_attention":
      return c.machine ? `${c.machine} needs attention` : "Needs attention";
    default:
      return "Not connected";
  }
}

export function resolveNote(c: ResolveConnection): string | null {
  switch (c.status) {
    case "connected":
      return c.resolveVersion ? `DaVinci Resolve Studio ${c.resolveVersion.replace(/^studio\s*/i, "")}` : null;
    case "offline":
      return "Turn that computer on and open the Cutline desktop app. If you used the command, connect again. New work waits until then.";
    case "needs_attention":
      return c.problem ?? "Open DaVinci Resolve Studio on that computer.";
    default:
      return "Needs DaVinci Resolve Studio on a Mac, Windows or Linux computer.";
  }
}

// ---- The helper inside the desktop app -----------------------------------------------------------

type Invoke = (command: string, args?: Record<string, unknown>) => Promise<unknown>;
export type HelperStatus = { running: boolean; python: boolean };

function invoker(): Invoke | null {
  const w = globalThis as { __TAURI__?: { core?: { invoke?: Invoke } } };
  return w.__TAURI__?.core?.invoke ?? null;
}

/** True in a desktop app that can connect by itself. */
export const hasHelper = () => invoker() !== null;

const OLD_APP = "This desktop app is too old to connect. Download the newest one, open it and try again.";

const readable = (e: unknown): Error => {
  const text = typeof e === "string" ? e : e instanceof Error ? e.message : "";
  if (/not found|not allowed/i.test(text) && /link_/.test(text)) return new Error(OLD_APP);
  return new Error(text || "The desktop app could not connect. Close it, open it again and try once more.");
};

/** Hands the code to the bundled helper. Rejects with words the person can read. */
export async function helperPair(code: string): Promise<void> {
  const invoke = invoker();
  if (!invoke) throw new Error(OLD_APP);
  try {
    await invoke("link_pair", { code });
  } catch (e) {
    throw readable(e);
  }
}

/** Null when the app cannot tell. */
export async function helperStatus(): Promise<HelperStatus | null> {
  try {
    return ((await invoker()?.("link_status")) as HelperStatus | undefined) ?? null;
  } catch {
    return null;
  }
}
