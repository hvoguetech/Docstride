import { cn } from "@/lib/utils"

/**
 * ROS status pill — a tinted pill with a colored dot (the green "Indexed" / indigo
 * "Processing" look). Built on the .pill-* classes in globals.css, so the palette lives in
 * one place. Pass a `status` string to auto-map to a tone, or force `tone` explicitly.
 */
export type PillTone = "ok" | "warn" | "err" | "info" | "muted"

// Common status vocabularies → tone. Extend as needed; unknown → muted.
const TONE_BY_STATUS: Record<string, PillTone> = {
  // success / healthy
  indexed: "ok", done: "ok", completed: "ok", complete: "ok", success: "ok", succeeded: "ok",
  passed: "ok", pass: "ok", ready: "ok", active: "ok", enabled: "ok", live: "ok", merged: "ok",
  approved: "ok", connected: "ok", healthy: "ok", resolved: "ok",
  // in progress / informational
  processing: "info", running: "info", pending: "info", queued: "info", in_progress: "info",
  in_review: "info", reviewing: "info", building: "info", syncing: "info", new: "info",
  // needs attention
  warning: "warn", blocked: "warn", stale: "warn", paused: "warn", draft: "warn",
  deprecated: "warn", degraded: "warn", partial: "warn",
  // failure / negative
  failed: "err", failure: "err", error: "err", errored: "err", rejected: "err",
  closed: "err", disconnected: "err", cancelled: "err", canceled: "err", offline: "err",
}

export function StatusPill({
  status,
  tone,
  label,
  className,
}: {
  status?: string | null
  tone?: PillTone
  label?: React.ReactNode
  className?: string
}) {
  const key = (status ?? "").toLowerCase().trim().replace(/[\s-]+/g, "_")
  const t = tone ?? TONE_BY_STATUS[key] ?? "muted"
  return (
    <span className={cn("pill", `pill-${t}`, className)}>
      <span className="dot" />
      {label ?? status ?? "—"}
    </span>
  )
}
