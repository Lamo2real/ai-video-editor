import type { Platform } from "../api/types";

export const PLATFORM_NAME: Record<Platform, string> = {
  youtube: "YouTube",
  instagram: "Instagram",
  facebook: "Facebook",
  tiktok: "TikTok",
};

/** 950 -> "950", 12_345 -> "12.3K", 2_000_000 -> "2M". */
export function compactNumber(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n)) return "0";
  const abs = Math.abs(n);
  const units: [number, string][] = [[1e9, "B"], [1e6, "M"], [1e3, "K"]];
  for (const [size, suffix] of units) {
    if (abs >= size) {
      const v = n / size;
      const text = v >= 100 ? Math.round(v).toString() : (Math.round(v * 10) / 10).toString();
      return `${text}${suffix}`;
    }
  }
  return Math.round(n).toString();
}

/** 0.0456 -> "4.6%", 0 -> "0%". */
export function percent(ratio: number | null | undefined): string {
  if (!ratio || !Number.isFinite(ratio)) return "0%";
  const v = ratio * 100;
  return `${v >= 10 ? Math.round(v) : Math.round(v * 10) / 10}%`;
}

/** Share of a target reached, clamped to 0..1. */
export function progress(current: number | null, target: number): number {
  if (current === null || !target) return 0;
  return Math.max(0, Math.min(1, current / target));
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function domainOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
