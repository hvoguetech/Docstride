/** Saved views: the filters of an issues list, under a name. The server stores them as-is. */
import type { DueFilter } from './issue-fields';

export type ViewFilters = {
  state: 'open' | 'closed' | 'all';
  mode: 'ready' | 'devdone' | null;
  involvement: 'all' | 'assigned' | 'created' | 'subscribed';
  search: string;
  label: string | null;
  assignee: string | null;
  milestone: string | null;
  release: string | null;
  type: string | null;
  status: string | null;
  due: DueFilter | null;
  layout: 'table' | 'cards' | 'board' | null;
};

export type SavedView = {
  id: string; name: string; filters: ViewFilters; shared: boolean; mine: boolean; owner: string | null;
};

export const DEFAULT_FILTERS: ViewFilters = {
  state: 'open', mode: null, involvement: 'all', search: '', label: null, assignee: null, milestone: null,
  release: null, type: null, status: null, due: null, layout: null,
};

/** Stored filters with anything missing filled in. */
export const readFilters = (raw: Partial<ViewFilters> | null | undefined): ViewFilters => ({ ...DEFAULT_FILTERS, ...(raw ?? {}) });

/** Do two sets of filters show the same list? (The layout is only compared when both name one.) */
export function sameFilters(a: ViewFilters, b: ViewFilters): boolean {
  return (Object.keys(DEFAULT_FILTERS) as (keyof ViewFilters)[]).every((k) =>
    k === 'layout' ? !a.layout || !b.layout || a.layout === b.layout : a[k] === b[k]);
}
