import type { Route } from "../router";

export type ChangeKind = "added" | "changed" | "fixed" | "removed";

export interface Change {
  kind: ChangeKind;
  text: string;
  /** Where to see it. "Show me" opens this screen and highlights `spot` there. */
  to?: Route;
  /** CSS selector of the part of the screen to highlight. */
  spot?: string;
}

export interface Release {
  /** Unique and increasing: the date, plus a letter for a second release that day. */
  id: string;
  date: string;
  title: string;
  changes: Change[];
}

/**
 * What changed in each release, newest first. Add an entry at the top with every
 * change people can notice; the app shows the unseen ones after it updates.
 */
export const RELEASES: Release[] = [
  {
    id: "2026-12-16a",
    date: "2026-12-16",
    title: "Pick your AI editor, and edits that copy your best videos",
    changes: [
      {
        kind: "added",
        text: "Choose which AI model edits your videos in Settings: GPT-6.3 Astra, Claude Fable 5.2, Claude Opus 5.5 or Claude Fable 5.1.",
        to: { name: "settings" },
        spot: "#ai-editor",
      },
      {
        kind: "changed",
        text: "GPT-6.3 Astra is now the default editor. If a model can't be reached, Claude Fable 5.1 steps in so your video is still made.",
      },
      {
        kind: "changed",
        text: "Each week Cutline studies your best videos from the last 8 weeks (views for their age, plus likes, comments and shares) and edits new videos to match their pacing, zooms, sounds and transitions.",
        to: { name: "stats" },
        spot: ".insight-card",
      },
      {
        kind: "changed",
        text: "Changes you make by hand to an edit count extra when Cutline learns your style.",
      },
      {
        kind: "added",
        text: "The Check your video step shows which model made the edit.",
      },
      {
        kind: "changed",
        text: "When an update is out, a notice appears at the bottom of the screen. Press Refresh and Cutline walks you through each new feature, opening it and ringing it in blue.",
      },
    ],
  },
  {
    id: "2026-12-15c",
    date: "2026-12-15",
    title: "See what changed after every update",
    changes: [
      {
        kind: "added",
        text: "When a new version is out, Cutline tells you. After you update, this panel lists what was added, changed, fixed or removed.",
      },
      {
        kind: "added",
        text: "Reopen this list any time from Settings.",
        to: { name: "settings" },
        spot: "#whats-new",
      },
      {
        kind: "fixed",
        text: "Stats no longer flickers or appears twice when you open it.",
        to: { name: "stats" },
        spot: ".stats .tiles",
      },
      {
        kind: "fixed",
        text: "The Your videos heading stays put while your videos load.",
        to: { name: "home" },
      },
    ],
  },
  {
    id: "2026-12-15b",
    date: "2026-12-15",
    title: "Smarter editing: timelapse, cut points and transitions",
    changes: [
      { kind: "added", text: "Long, slow, silent shots become a sped up timelapse with a slight zoom." },
      { kind: "added", text: "Shots can join with a whip, a zoom through or a dip to black, besides a straight cut." },
      { kind: "changed", text: "The AI picks cut points on word boundaries and on movement, and keeps the rhythm varied." },
      { kind: "changed", text: "Finished videos get a light color grade." },
      { kind: "added", text: "In the shot editor you can set a shot's speed and how it joins the shot before." },
    ],
  },
  {
    id: "2026-12-15a",
    date: "2026-12-15",
    title: "Invite-only accounts",
    changes: [
      { kind: "added", text: "The owner can add people, turn their access off or on, and remove them from the Users screen." },
      { kind: "changed", text: "Only invited people can create an account." },
    ],
  },
];

export const LATEST = RELEASES[0];

/** Releases newer than the last one this person has seen. Nothing for a first visit. */
export function unseenReleases(lastSeen: string | null, releases: Release[] = RELEASES): Release[] {
  if (!lastSeen) return [];
  const i = releases.findIndex((r) => r.id === lastSeen);
  // An id we no longer list is older than everything here: show the latest only.
  if (i === -1) return releases.slice(0, 1);
  return releases.slice(0, i);
}

/** True when the server has a different build than the one running. */
export function isNewBuild(remote: string | undefined | null, running: string): boolean {
  return Boolean(remote) && running !== "dev" && remote !== running;
}

export const KIND_LABEL: Record<ChangeKind, string> = {
  added: "Added",
  changed: "Changed",
  fixed: "Fixed",
  removed: "Removed",
};
