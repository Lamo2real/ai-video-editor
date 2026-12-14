import type { Platform } from "../api/types";
import { PLATFORM_NAME } from "../lib/format";

// Simple monochrome letter marks drawn for this app (not the platforms' logos).
const LETTER: Record<Platform, string> = { youtube: "Y", instagram: "I", facebook: "F", tiktok: "T" };

export function PlatformMark({ platform, size = 32 }: { platform: Platform; size?: number }) {
  return (
    <span
      className={`pmark pmark-${platform}`}
      style={{ width: size, height: size, fontSize: Math.round(size * 0.44) }}
      role="img"
      aria-label={PLATFORM_NAME[platform]}
    >
      {LETTER[platform]}
    </span>
  );
}
