import { describe, expect, it } from 'vitest';
import { DEFAULT_FILTERS, readFilters, sameFilters } from './saved-views';

describe('saved view filters', () => {
  it('fills in whatever a stored view left out', () => {
    expect(readFilters({ type: 'bug' })).toEqual({ ...DEFAULT_FILTERS, type: 'bug' });
    expect(readFilters(null)).toEqual(DEFAULT_FILTERS);
  });
  it('notices a changed filter', () => {
    expect(sameFilters(DEFAULT_FILTERS, DEFAULT_FILTERS)).toBe(true);
    expect(sameFilters(DEFAULT_FILTERS, { ...DEFAULT_FILTERS, label: 'ui' })).toBe(false);
  });
  it('ignores the layout when a view names none', () => {
    expect(sameFilters(DEFAULT_FILTERS, { ...DEFAULT_FILTERS, layout: 'board' })).toBe(true);
    expect(sameFilters({ ...DEFAULT_FILTERS, layout: 'table' }, { ...DEFAULT_FILTERS, layout: 'board' })).toBe(false);
  });
});
