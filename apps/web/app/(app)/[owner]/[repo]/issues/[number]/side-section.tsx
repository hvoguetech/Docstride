'use client';

import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

/*
 * Building blocks of the issue page's side panel: group headings (PROPERTIES · LIFECYCLE · LINKS ·
 * DEVELOPMENT) and compact sections — one row with an icon, a title, a count and an action (+ or
 * upload). A section's list or form shows under its row only when there is one, so an empty
 * section stays a single line (its count says 0).
 */

export function SideHeading({ children, right, className }: { children: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-h-6 items-center gap-2', className)}>
      <h2 className="text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">{children}</h2>
      {right && <div className="ml-auto flex items-center">{right}</div>}
    </div>
  );
}

export function SideSection({ icon: Icon, title, count, action, hint, children, className }: {
  icon: LucideIcon;
  title: string;
  /** Shown at the row's right end — a number, or a short status such as "Install app". */
  count?: ReactNode;
  /** The row's button (+ / upload); a same-size spacer keeps the counts aligned when absent. */
  action?: ReactNode;
  /** Explains the section on hover (e.g. how commits get linked). */
  hint?: string;
  children?: ReactNode;
  className?: string;
}) {
  return (
    <section className={className}>
      <div className="flex h-8 items-center gap-2.5">
        <Icon aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
        <h3 className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground" title={hint}>{title}</h3>
        {count != null && count !== false && (
          <span className="min-w-0 max-w-[150px] shrink-0 truncate text-right text-[12px] tabular-nums text-muted-foreground">{count}</span>
        )}
        {action ?? <span aria-hidden className="w-6 shrink-0" />}
      </div>
      {children ? <div className="pb-2 pl-[26px]">{children}</div> : null}
    </section>
  );
}

/** The small button at the right end of a SideSection row (its label is also its tooltip). */
export function SideAction({ label, onClick, disabled, expanded, children }: {
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  expanded?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-expanded={expanded}
      title={label}
      onClick={onClick}
      disabled={disabled}
      className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
    >
      {children}
    </button>
  );
}
