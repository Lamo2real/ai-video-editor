import { Icon } from "./Icon";
import { isInstalled } from "./InstallPrompt";
import { DOWNLOADS, desktopOs } from "../lib/desktop";

/** One click downloads the installer for this computer. Renders nothing where a desktop app makes no sense. */
export function DesktopDownload({ variant = "full", always }: { variant?: "full" | "compact"; always?: boolean }) {
  // `always`: offer it inside an installed app too, for people who need the newest desktop app to connect.
  const os = desktopOs(navigator.userAgent, !always && isInstalled(), navigator.maxTouchPoints);
  if (!os) return null;
  const d = DOWNLOADS[os];
  const other = DOWNLOADS[os === "mac" ? "windows" : "mac"];
  return (
    <div className={`desktop-dl desktop-dl-${variant}`}>
      <a className="btn btn-secondary desktop-dl-btn" href={d.url} download>
        <Icon name="download" />
        <span>{variant === "compact" ? "Desktop app" : d.label}</span>
      </a>
      {variant === "full" && (
        <p className="muted small">
          {d.note}. Also on <a href={other.url} download>{os === "mac" ? "Windows" : "Mac"}</a>
        </p>
      )}
    </div>
  );
}
