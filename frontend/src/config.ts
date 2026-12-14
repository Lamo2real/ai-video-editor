export type AppConfig = {
  region: string;
  userPoolId: string;
  userPoolClientId: string;
  apiBase: string;
};

export const isMock = import.meta.env.VITE_MOCK === "1";

export async function loadConfig(): Promise<AppConfig> {
  if (isMock) {
    return { region: "mock", userPoolId: "mock", userPoolClientId: "mock", apiBase: "/api" };
  }
  const res = await fetch("/config.json", { cache: "no-store" });
  if (!res.ok) throw new Error("The app could not load its settings. Check your connection and reload.");
  const cfg = (await res.json()) as Partial<AppConfig>;
  if (!cfg.region || !cfg.userPoolId || !cfg.userPoolClientId) {
    throw new Error("The app settings are incomplete. Please try again later.");
  }
  return { apiBase: "/api", ...cfg } as AppConfig;
}
