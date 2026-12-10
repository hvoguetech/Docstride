/**
 * Repository statuses: the statuses an issue in one repository can be in, and the columns of its board
 * (GET /repos/{owner}/{repo}/statuses). Six are predefined — To do (`open`), In progress, Waiting, Blocked,
 * Dev done, Closed — and owners / admins add custom ones before Closed. Hidden statuses get no column and
 * aren't offered in the picker; issues already in one stay there.
 */
import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';

export const STATUS_COLORS = ['grey', 'blue', 'amber', 'red', 'purple', 'green', 'teal', 'pink', 'orange'] as const;
export type StatusColor = (typeof STATUS_COLORS)[number];

export const STATUS_COLOR_NAME: Record<StatusColor, string> = {
  grey: 'Grey', blue: 'Blue', amber: 'Amber', red: 'Red', purple: 'Purple', green: 'Green',
  teal: 'Teal', pink: 'Pink', orange: 'Orange',
};

/** The dot / swatch fill and the text tone for each colour (light and dark). */
export const STATUS_DOT: Record<string, string> = {
  grey: 'bg-zinc-400 dark:bg-zinc-500',
  blue: 'bg-blue-500',
  amber: 'bg-amber-500',
  red: 'bg-red-500',
  purple: 'bg-violet-500',
  green: 'bg-emerald-500',
  teal: 'bg-teal-500',
  pink: 'bg-pink-500',
  orange: 'bg-orange-500',
};
export const STATUS_TEXT: Record<string, string> = {
  grey: 'text-muted-foreground',
  blue: 'text-blue-600 dark:text-blue-400',
  amber: 'text-amber-600 dark:text-amber-400',
  red: 'text-red-600 dark:text-red-400',
  purple: 'text-violet-600 dark:text-violet-400',
  green: 'text-emerald-600 dark:text-emerald-400',
  teal: 'text-teal-600 dark:text-teal-400',
  pink: 'text-pink-600 dark:text-pink-400',
  orange: 'text-orange-600 dark:text-orange-400',
};

export type RepoStatus = {
  key: string;
  label: string;
  color: string;
  position: number;
  predefined: boolean;
  hidden: boolean;
  can_hide: boolean;
  issue_count: number;
};

export type StatusesPayload = { statuses: RepoStatus[]; can_manage: boolean };

/** Used until the repository's statuses load (and if they can't): the predefined set. */
export const DEFAULT_STATUSES: RepoStatus[] = [
  ['open', 'To do', 'grey'], ['in_progress', 'In progress', 'blue'], ['waiting', 'Waiting', 'amber'],
  ['blocked', 'Blocked', 'red'], ['dev_done', 'Dev done', 'purple'], ['closed', 'Closed', 'purple'],
].map(([key, label, color], i) => ({
  key, label, color, position: i, predefined: true, hidden: false,
  can_hide: key !== 'open' && key !== 'closed', issue_count: 0,
}));

/** Which status an issue shows in: a closed issue is Closed; an open issue whose status isn't one of the
 * repository's (or says closed) is To do. */
export function columnOf(issue: { state: string; status?: string | null }, keys: Iterable<string>): string {
  if (issue.state === 'closed') return 'closed';
  const s = issue.status;
  if (s && s !== 'closed' && new Set(keys).has(s)) return s;
  return 'open';
}

/** The board: one column per visible status (Closed / open ones as asked), each with its issues, and how
 * many of the given issues are in hidden statuses. With `showHidden` the hidden columns are included too. */
export function groupBoard<T extends { state: string; status?: string | null }>(
  issues: T[],
  statuses: RepoStatus[],
  opts: { showOpen: boolean; showClosed: boolean; showHidden?: boolean },
): { columns: (RepoStatus & { items: T[] })[]; hiddenCount: number } {
  const keys = statuses.map((s) => s.key);
  const hidden = new Set(statuses.filter((s) => s.hidden).map((s) => s.key));
  const by = new Map<string, T[]>();
  let hiddenCount = 0;
  for (const i of issues) {
    const k = columnOf(i, keys);
    if (hidden.has(k)) hiddenCount += 1;
    const arr = by.get(k);
    if (arr) arr.push(i);
    else by.set(k, [i]);
  }
  const columns = statuses
    .filter((s) => (s.key === 'closed' ? opts.showClosed : opts.showOpen))
    .filter((s) => !s.hidden || opts.showHidden)
    .map((s) => ({ ...s, items: by.get(s.key) ?? [] }));
  return { columns, hiddenCount };
}

/** A repository's statuses, with a reload. Falls back to the predefined set. */
export function useRepoStatuses(owner: string | undefined, repo: string | undefined) {
  const [data, setData] = useState<StatusesPayload | null>(null);
  const [error, setError] = useState<string | null>(null);
  const base = owner && repo ? `/repos/${owner}/${repo}/statuses` : null;
  const reload = useCallback(async () => {
    if (!base) return;
    try {
      setData(await apiFetch<StatusesPayload>(base));
      setError(null);
    } catch (e: any) {
      setError(e?.message || 'Could not load statuses');
    }
  }, [base]);
  useEffect(() => { reload(); }, [reload]);
  return {
    statuses: data?.statuses ?? DEFAULT_STATUSES,
    canManage: !!data?.can_manage,
    loaded: !!data,
    error,
    base,
    reload,
    setData,
  };
}
