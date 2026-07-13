import { cn } from '@/lib/utils';

/**
 * Color styling for an issue's work type (task | bug | feature | epic | chore | ticket).
 * Mirrors the group-kind palette in groups-tree-view.tsx so epics read as purple
 * consistently across the app. Unknown/other types fall back to the muted default.
 */
export function getIssueTypeBadgeStyle(type: string): string {
  switch (type) {
    case 'epic':
      return 'bg-purple-100 text-purple-800 border-purple-200 dark:bg-purple-900/30 dark:text-purple-300 dark:border-purple-800';
    case 'feature':
      return 'bg-blue-100 text-blue-800 border-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:border-blue-800';
    case 'bug':
      return 'bg-red-100 text-red-800 border-red-200 dark:bg-red-900/30 dark:text-red-300 dark:border-red-800';
    case 'ticket':
      return 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-800';
    case 'chore':
    case 'task':
    default:
      return 'bg-gray-100 text-gray-700 border-gray-200 dark:bg-gray-800 dark:text-gray-300 dark:border-gray-700';
  }
}

interface IssueTypeBadgeProps {
  type?: string | null;
  /** Hide the badge for plain "task" (the implicit default) to cut list noise. */
  hideTask?: boolean;
  className?: string;
}

/**
 * A small uppercase pill labelling an issue's work type. Epics stand out in purple.
 * Pass `hideTask` on dense surfaces (list rows, board cards) so the ubiquitous
 * default "task" doesn't add noise; epics/bugs/features still render.
 */
export function IssueTypeBadge({ type, hideTask = false, className }: IssueTypeBadgeProps) {
  const t = (type || 'task').toLowerCase();
  if (hideTask && t === 'task') return null;
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-md border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide',
        getIssueTypeBadgeStyle(t),
        className,
      )}
    >
      {t}
    </span>
  );
}
