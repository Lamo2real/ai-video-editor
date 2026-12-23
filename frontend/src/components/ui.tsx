import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Icon, type IconName } from "./Icon";
import type { ProjectStatus } from "../api/types";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "md" | "lg";
  icon?: IconName;
  busy?: boolean;
  /** The action just worked: the icon turns into a check. */
  done?: boolean;
};

export function Button({ variant = "secondary", size = "md", icon, busy, done, children, className = "", disabled, ...rest }: ButtonProps) {
  return (
    <button
      className={`btn btn-${variant} btn-${size} ${busy ? "is-busy" : ""} ${className}`}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {busy ? (
        <span className="spinner" aria-hidden />
      ) : done ? (
        <span className="check-morph"><Icon name="check" /></span>
      ) : icon ? (
        <Icon name={icon} />
      ) : null}
      {children && <span>{children}</span>}
    </button>
  );
}

export function IconButton({ icon, label, ...rest }: ButtonHTMLAttributes<HTMLButtonElement> & { icon: IconName; label: string }) {
  return (
    <button className="icon-btn" aria-label={label} title={label} {...rest}>
      <Icon name={icon} />
    </button>
  );
}

const STATUS_TEXT: Record<ProjectStatus, string> = {
  draft: "Not made yet",
  processing: "Working on it",
  ready: "Ready",
  failed: "Needs attention",
};

export function StatusChip({ status }: { status: ProjectStatus }) {
  return <span className={`chip chip-${status}`}>{STATUS_TEXT[status]}</span>;
}

export function Notice({ tone = "error", children }: { tone?: "error" | "info" | "alert"; children: ReactNode }) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      <Icon name={tone === "info" ? "check" : "alert"} />
      <div>{children}</div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}
