import type { ReactNode } from 'react';
import type { LucideIcon } from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Page title row used by every list page (Specs, Specs Board, Notes, Documents…): a 2xl title with
 * a muted icon, a one-line description 4px below, and an optional slot on the right (a card, a
 * button). Pages sit directly under the app header — no breadcrumb.
 */
export function PageHeader({
  icon: Icon,
  title,
  description,
  actions,
  truncateDescription = false,
  className,
}: {
  icon?: LucideIcon;
  title: ReactNode;
  description?: ReactNode;
  /** Right side of the row (e.g. the methodology / workspace card). */
  actions?: ReactNode;
  /** Keep the description on one line (ellipsis), e.g. when the content below sizes itself to the window. */
  truncateDescription?: boolean;
  className?: string;
}) {
  return (
    <div className={cn('flex flex-wrap items-start justify-between gap-4', className)}>
      <div className="min-w-0">
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          {Icon && <Icon className="h-6 w-6 shrink-0 text-muted-foreground" />}
          <span>{title}</span>
        </h1>
        {description && (
          <p className={cn('mt-1 text-sm text-muted-foreground', truncateDescription && 'truncate')}>{description}</p>
        )}
      </div>
      {actions}
    </div>
  );
}
