/** Shared approval-run status labels + STATIC Tailwind class maps (atlas #681).
 *  Static maps only — the standalone build purges interpolated color classes. */

export const APPROVAL_STATUS_LABEL: Record<string, string> = {
  running: 'Running',
  awaiting_agent: 'Awaiting agent',
  blocked: 'Blocked on a question',
  awaiting_final_approval: 'Ready for final approval',
  approved: 'Approved',
  needs_rework: 'Sent back for rework',
  rejected: 'Rejected',
  cancelled: 'Cancelled',
};

// Text color (for inline chips/rows).
export const APPROVAL_STATUS_CLS: Record<string, string> = {
  running: 'text-blue-600',
  awaiting_agent: 'text-blue-600',
  blocked: 'text-amber-600',
  awaiting_final_approval: 'text-violet-600',
  approved: 'text-emerald-600',
  needs_rework: 'text-amber-600',
  rejected: 'text-destructive',
  cancelled: 'text-muted-foreground',
};

// Filled badge (bg + text) for the doc-header badge + inbox chips.
export const APPROVAL_STATUS_BADGE: Record<string, string> = {
  running: 'bg-blue-50 text-blue-700',
  awaiting_agent: 'bg-blue-50 text-blue-700',
  blocked: 'bg-amber-50 text-amber-700',
  awaiting_final_approval: 'bg-violet-50 text-violet-700',
  approved: 'bg-emerald-50 text-emerald-700',
  needs_rework: 'bg-amber-50 text-amber-700',
  rejected: 'bg-red-50 text-red-700',
  cancelled: 'bg-muted text-muted-foreground',
};

export const APPROVAL_TERMINAL = new Set(['approved', 'rejected', 'cancelled', 'needs_rework']);
