import type { Platform } from "../api/types";
import facebook from "../assets/logos/facebook.svg";
import instagram from "../assets/logos/instagram.svg";
import tiktok from "../assets/logos/tiktok.svg";
import youtube from "../assets/logos/youtube.svg";
import { PLATFORM_NAME } from "../lib/format";

// The platforms' own logos, in their own colors. Don't recolor or redraw them.
const LOGO: Record<Platform, string> = { youtube, instagram, facebook, tiktok };

export function PlatformMark({ platform, size = 32 }: { platform: Platform; size?: number }) {
  return <img className="pmark" src={LOGO[platform]} width={size} height={size} alt={PLATFORM_NAME[platform]} />;
}
