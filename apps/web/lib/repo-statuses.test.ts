import { describe, expect, it } from 'vitest';
import { DEFAULT_STATUSES, columnOf, groupBoard, type RepoStatus } from './repo-statuses';

const custom = (key: string, extra: Partial<RepoStatus> = {}): RepoStatus => ({
  key, label: key, color: 'teal', position: 0, predefined: false, hidden: false, can_hide: true, issue_count: 0, ...extra,
});
// To do, In progress, Waiting, Blocked, Dev done, In review (custom), Closed
const STATUSES = [...DEFAULT_STATUSES.slice(0, -1), custom('in_review'), DEFAULT_STATUSES[DEFAULT_STATUSES.length - 1]];
const keys = STATUSES.map((s) => s.key);

describe('columnOf', () => {
  it('puts closed issues in Closed whatever their status says', () => {
    expect(columnOf({ state: 'closed', status: 'blocked' }, keys)).toBe('closed');
  });
  it('uses the status of an open issue when the repository has it', () => {
    expect(columnOf({ state: 'open', status: 'in_review' }, keys)).toBe('in_review');
  });
  it('falls back to To do for unknown, missing or closed statuses on an open issue', () => {
    expect(columnOf({ state: 'open', status: 'gone' }, keys)).toBe('open');
    expect(columnOf({ state: 'open', status: null }, keys)).toBe('open');
    expect(columnOf({ state: 'open', status: 'closed' }, keys)).toBe('open');
  });
});

describe('groupBoard', () => {
  const issues = [
    { n: 1, state: 'open', status: 'open' },
    { n: 2, state: 'open', status: 'in_review' },
    { n: 3, state: 'open', status: 'waiting' },
    { n: 4, state: 'closed', status: 'closed' },
  ];

  it('makes one column per status in the repository order', () => {
    const { columns } = groupBoard(issues, STATUSES, { showOpen: true, showClosed: true });
    expect(columns.map((c) => c.key)).toEqual(keys);
    expect(columns.find((c) => c.key === 'in_review')!.items.map((i) => i.n)).toEqual([2]);
    expect(columns.find((c) => c.key === 'closed')!.items.map((i) => i.n)).toEqual([4]);
  });

  it('leaves Closed out on the Open tab and open columns out on the Closed tab', () => {
    expect(groupBoard(issues, STATUSES, { showOpen: true, showClosed: false }).columns.map((c) => c.key)).not.toContain('closed');
    expect(groupBoard(issues, STATUSES, { showOpen: false, showClosed: true }).columns.map((c) => c.key)).toEqual(['closed']);
  });

  it('drops hidden statuses and counts the issues in them', () => {
    const hidden = STATUSES.map((s) => (s.key === 'waiting' ? { ...s, hidden: true } : s));
    const { columns, hiddenCount } = groupBoard(issues, hidden, { showOpen: true, showClosed: true });
    expect(columns.map((c) => c.key)).not.toContain('waiting');
    expect(hiddenCount).toBe(1);
    const shown = groupBoard(issues, hidden, { showOpen: true, showClosed: true, showHidden: true });
    expect(shown.columns.find((c) => c.key === 'waiting')!.items.map((i) => i.n)).toEqual([3]);
  });
});
