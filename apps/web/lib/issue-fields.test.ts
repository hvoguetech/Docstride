import { describe, expect, it } from 'vitest';
import { dueTone, formatDue, matchesDue, pointsLabel } from './issue-fields';

const today = '2026-12-29';

describe('due dates', () => {
  it('marks past dates overdue, near ones soon, the rest later', () => {
    expect(dueTone('2026-12-28', 'open', today)).toBe('overdue');
    expect(dueTone(today, 'open', today)).toBe('soon');
    expect(dueTone('2026-12-31', 'open', today)).toBe('soon');
    expect(dueTone('2027-01-01', 'open', today)).toBe('later');
  });
  it('never calls a closed issue overdue', () => {
    expect(dueTone('2026-01-01', 'closed', today)).toBe('later');
    expect(matchesDue('overdue', '2026-01-01', 'closed', today)).toBe(false);
  });
  it('filters overdue, next 7 days (across the year end) and no date', () => {
    expect(matchesDue('overdue', '2026-12-28', 'open', today)).toBe(true);
    expect(matchesDue('overdue', today, 'open', today)).toBe(false);
    expect(matchesDue('week', '2027-01-05', 'open', today)).toBe(true);
    expect(matchesDue('week', '2027-01-06', 'open', today)).toBe(false);
    expect(matchesDue('none', null, 'open', today)).toBe(true);
    expect(matchesDue('none', today, 'open', today)).toBe(false);
  });
  it('shows the year only when it differs', () => {
    expect(formatDue('2026-12-31', today)).toBe('Dec 31');
    expect(formatDue('2027-01-15', today)).toBe('Jan 15, 2027');
  });
  it('words points', () => {
    expect([pointsLabel(1), pointsLabel(5)]).toEqual(['1 point', '5 points']);
  });
});
