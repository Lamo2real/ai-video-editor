import { describe, expect, it } from "vitest";
import { DOWNLOADS, desktopOs } from "./desktop";

const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";
const WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36";
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148";

describe("desktopOs", () => {
  it("picks the installer for the computer", () => {
    expect(desktopOs(MAC, false)).toBe("mac");
    expect(desktopOs(WIN, false)).toBe("windows");
  });
  it("offers nothing on phones or inside the installed app", () => {
    expect(desktopOs(IPHONE, false)).toBeNull();
    expect(desktopOs(WIN, true)).toBeNull();
  });
  it("links straight to the release files", () => {
    expect(DOWNLOADS.mac.url).toMatch(/releases\/latest\/download\/Cutline-Mac\.dmg$/);
    expect(DOWNLOADS.windows.url).toMatch(/Cutline-Windows-Setup\.exe$/);
  });
});
