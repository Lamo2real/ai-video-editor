const BASE = "https://github.com/Lamo2real/ai-video-editor/releases/latest/download";

export type DesktopOs = "mac" | "windows" | null;

/** Which desktop installer fits this computer, or null on phones, tablets and inside an installed app. */
export function desktopOs(ua: string, installed: boolean, touchPoints = 0): DesktopOs {
  if (installed || /Android|iPhone|iPad|iPod|Mobile/i.test(ua)) return null;
  if (/Macintosh|Mac OS X/i.test(ua)) return touchPoints > 1 ? null : "mac"; // iPads report as Mac with touch
  if (/Windows/i.test(ua)) return "windows";
  return null;
}

export const DOWNLOADS = {
  mac: { url: `${BASE}/Cutline-Mac.dmg`, label: "Download for Mac", note: "Open the file and drag Cutline to Applications" },
  windows: { url: `${BASE}/Cutline-Windows-Setup.exe`, label: "Download for Windows", note: "Run the file to install Cutline" },
} as const;
