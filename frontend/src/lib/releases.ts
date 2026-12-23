import type { Route } from "../router";

export type ChangeKind = "added" | "changed" | "fixed" | "removed";

export interface Change {
  kind: ChangeKind;
  text: string;
  /** Where to see it. "Show me" opens this screen and highlights `spot` there. */
  to?: Route;
  /** CSS selector of the part of the screen to highlight. */
  spot?: string;
  /** Shown only to the owner (admin). */
  ownerOnly?: boolean;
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
    id: "2026-12-23c",
    date: "2026-12-23",
    title: "Rename and delete your videos",
    changes: [
      {
        kind: "added",
        text: "The ... button on each video lets you open, rename or delete it. The same menu is next to the name inside a video.",
        to: { name: "home" },
        spot: ".video-grid .more",
      },
      {
        kind: "added",
        text: "You can delete a video while it is being made or waiting for your computer. The work stops first.",
      },
    ],
  },
  {
    id: "2026-12-23b",
    date: "2026-12-23",
    title: "Real platform logos",
    changes: [
      {
        kind: "changed",
        text: "YouTube, Instagram, Facebook, TikTok and DaVinci Resolve now show their real logos instead of letters.",
        to: { name: "settings" },
        spot: "#accounts",
      },
    ],
  },
  {
    id: "2026-12-23a",
    date: "2026-12-23",
    title: "Your videos are now edited in DaVinci Resolve",
    changes: [
      {
        kind: "changed",
        text: "All editing now happens in DaVinci Resolve Studio on your own computer. You need to connect it before you can make or change a video. It has to be the paid Studio edition.",
        to: { name: "settings" },
        spot: "#davinci",
      },
      {
        kind: "added",
        text: "A DaVinci step between Add clips and Make video. Connect once from the desktop app or with one command, and the step is done for every video after that.",
      },
      {
        kind: "added",
        text: "Ask AI on Check it. Write what you want changed, like warmer colors or faster cuts, and the AI has DaVinci Resolve do it.",
      },
      {
        kind: "changed",
        text: "Pick your AI editor right on Make video: Claude Opus 5.6 or GPT-6.3 Astra. The older models are gone.",
        to: { name: "settings" },
        spot: "#ai-editor",
      },
      {
        kind: "added",
        text: "See how far your video is in percent, what to do when your computer is offline, and cancel at any time.",
      },
      {
        kind: "changed",
        text: "Buttons react when you press them, with a soft ripple of light and a small spring.",
      },
    ],
  },
  {
    id: "2026-12-20a",
    date: "2026-12-20",
    title: "Tell the AI what you want",
    changes: [
      {
        kind: "added",
        text: "Describe your video on Add clips, like football highlights with every dribble and goal. The AI follows it first. One tap on an idea gives you a good start.",
      },
      {
        kind: "added",
        text: "Add an example video you like. Your video copies its pace and look.",
      },
      {
        kind: "changed",
        text: "The AI now finds the big moments in your clips, keeps the main person in the middle and keeps the ball or product in view, even in wide footage.",
      },
    ],
  },
  {
    id: "2026-12-18a",
    date: "2026-12-18",
    title: "Edits that fit the phone screen",
    changes: [
      {
        kind: "changed",
        text: "Captions now sit in the middle of the screen, across the chest, never down where TikTok, Reels and Shorts put their buttons and description.",
      },
      {
        kind: "changed",
        text: "The AI frames every talking shot with the eyes on the upper third, and keeps faces and products out of the areas the apps cover.",
      },
    ],
  },
  {
    id: "2026-12-17b",
    date: "2026-12-17",
    title: "Invite people with one email",
    changes: [
      {
        kind: "added",
        text: "Type a name and an email on Users and press Send invite. They get a friendly email with one button that signs them in. They choose a password and they're ready.",
        to: { name: "users" },
        spot: ".user-add",
        ownerOnly: true,
      },
      {
        kind: "added",
        text: "Rename anyone from the ... menu next to them. Invites that ran out show in orange with a Send again button.",
        to: { name: "users" },
        spot: "#people",
        ownerOnly: true,
      },
      {
        kind: "changed",
        text: "The forgot password email now has a button that takes you straight to choosing a new password. Passwords need at least 10 characters.",
      },
      {
        kind: "removed",
        text: "Creating an account without an invite. Cutline is invite only, and your invite comes by email.",
      },
    ],
  },
  {
    id: "2026-12-17a",
    date: "2026-12-17",
    title: "Drag clips in from anywhere",
    changes: [
      {
        kind: "added",
        text: "On Add clips, drag videos straight from a folder or your desktop and let go anywhere on the page. The screen shows how many clips you're adding before you drop them.",
      },
      {
        kind: "fixed",
        text: "A file dropped outside the drop area no longer opens in the browser and takes you out of Cutline.",
      },
      {
        kind: "removed",
        text: "The small line and dot under the step bar, which didn't point at anything.",
      },
    ],
  },
  {
    id: "2026-12-16d",
    date: "2026-12-16",
    title: "A new Cutline logo",
    changes: [
      {
        kind: "changed",
        text: "Cutline has a new, simpler logo: a circle cut in two. You'll see it here, on your home screen icon and in the desktop app after its next update.",
        spot: ".brand",
      },
    ],
  },
  {
    id: "2026-12-16c",
    date: "2026-12-16",
    title: "AI editor list loads every time",
    changes: [
      {
        kind: "fixed",
        text: "Settings could show \"Something went wrong\" under AI editor. The model list now loads right away, with a Try again button if your connection drops.",
        to: { name: "settings" },
        spot: "#ai-editor",
      },
    ],
  },
  {
    id: "2026-12-16b",
    date: "2026-12-16",
    title: "Full access to everyone's videos for the admin",
    changes: [
      {
        kind: "added",
        text: "On the Users screen, Open videos lets you see, change, remake and delete any person's videos and see their stats.",
        to: { name: "users" },
        spot: "#people",
        ownerOnly: true,
      },
      {
        kind: "added",
        text: "While you work on someone's account, a blue bar at the top says whose it is. Back to my account returns you to yours. Posting and connected accounts stay with them.",
        ownerOnly: true,
      },
    ],
  },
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

/** Drops changes meant only for the owner, and releases left empty by that. */
export function forViewer(releases: Release[], owner: boolean): Release[] {
  if (owner) return releases;
  return releases
    .map((r) => ({ ...r, changes: r.changes.filter((c) => !c.ownerOnly) }))
    .filter((r) => r.changes.length > 0);
}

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
