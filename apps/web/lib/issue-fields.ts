/**
 * Due dates and estimates. A due date is a calendar day ("2027-01-15"), so it is read and compared as
 * the viewer's local day and never shifted by a time zone.
 */
export const ESTIMATES = [1, 2, 3, 5, 8, 13] as const;

export type DueFilter = 'overdue' | 'week' | 'none';
export const DUE_FILTER_LABEL: Record<DueFilter, string> = {
  overdue: 'Overdue', week: 'Due in 7 days', none: 'No due date',
};

export const pointsLabel = (n: number) => `${n} point${n === 1 ? '' : 's'}`;

/** A Date as "YYYY-MM-DD" in local time. */
export function isoDay(d: Date = new Date()): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

function addDays(day: string, n: number): string {
  const [y, m, d] = day.split('-').map(Number);
  return isoDay(new Date(y, m - 1, d + n));
}

/** "Jan 15", with the year when it isn't this year. */
export function formatDue(day: string, today: string = isoDay()): string {
  const [y, m, d] = day.split('-').map(Number);
  const opts: Intl.DateTimeFormatOptions = { month: 'short', day: 'numeric' };
  if (String(y) !== today.slice(0, 4)) opts.year = 'numeric';
  return new Date(y, m - 1, d).toLocaleDateString('en-US', opts);
}

/** How urgent a due date looks. A closed issue is never overdue. */
export function dueTone(day: string, state: string, today: string = isoDay()): 'overdue' | 'soon' | 'later' {
  if (state === 'closed') return 'later';
  if (day < today) return 'overdue';
  return day <= addDays(today, 2) ? 'soon' : 'later';
}

export const DUE_TONE_CLASS: Record<ReturnType<typeof dueTone>, string> = {
  overdue: 'text-red-600 dark:text-red-400',
  soon: 'text-amber-700 dark:text-amber-300',
  later: 'text-muted-foreground',
};

export function matchesDue(filter: DueFilter, day: string | null, state: string, today: string = isoDay()): boolean {
  if (filter === 'none') return !day;
  if (!day || state === 'closed') return false;
  if (filter === 'overdue') return day < today;
  return day >= today && day <= addDays(today, 7);
}
