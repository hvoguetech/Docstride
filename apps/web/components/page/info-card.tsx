import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Small card for the right of a PageHeader: an icon tile, a caption and a value, and an optional
 * action (e.g. "Methodology · gstack · 12-stage pipeline [Change]", "Workspace · Acme [Change]").
 */
export function InfoCard({
  icon: Icon,
  iconSlot,
  label,
  children,
  action,
  title,
  className,
}: {
  icon?: LucideIcon;
  /** Replaces the icon (e.g. a spinner while saving). */
  iconSlot?: ReactNode;
  label: ReactNode;
  /** The value line. */
  children: ReactNode;
  action?: ReactNode;
  /** Native tooltip for the whole card. */
  title?: string;
  className?: string;
}) {
  return (
    <div
      className={cn('flex items-center gap-3 rounded-lg border bg-card py-2 pl-3', action ? 'pr-2' : 'pr-4', className)}
      title={title}
    >
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-accent text-primary">
        {iconSlot ?? (Icon && <Icon className="h-4 w-4" />)}
      </span>
      <div className="min-w-0">
        <div className="text-xs text-muted-foreground">{label}</div>
        <div className="truncate text-sm font-medium">{children}</div>
      </div>
      {action}
    </div>
  );
}

/** Same-size placeholder while an InfoCard's data loads, so the header doesn't jump. */
export function InfoCardSkeleton({ className }: { className?: string }) {
  return <div className={cn('h-[54px] w-72 animate-pulse rounded-lg border bg-card', className)} aria-hidden />;
}
