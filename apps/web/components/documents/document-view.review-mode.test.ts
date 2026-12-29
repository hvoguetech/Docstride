import { describe, expect, it } from 'vitest';
import { groupByRound, hasPendingReviewFor } from './document-view';

// A person asked to review a doc opens it in the reading view (where they can annotate text, mockups
// and diagrams and submit one review), even if they could also edit it.
describe('hasPendingReviewFor', () => {
  const reviews = [
    { reviewer_username: 'alice', status: 'pending' },     // newest first, as the API returns them
    { reviewer_username: 'alice', status: 'changes_requested' },
    { reviewer_username: 'bob', status: 'approved' },
  ];

  it('is true while my latest review request is pending', () => {
    expect(hasPendingReviewFor(reviews, 'alice')).toBe(true);
  });

  it('is false once I have answered, or when I was never asked', () => {
    expect(hasPendingReviewFor(reviews, 'bob')).toBe(false);
    expect(hasPendingReviewFor(reviews, 'carol')).toBe(false);
    expect(hasPendingReviewFor([{ reviewer_username: 'alice', status: 'approved' }, { reviewer_username: 'alice', status: 'pending' }], 'alice')).toBe(false);
  });

  it('is false before we know who I am or what the reviews are', () => {
    expect(hasPendingReviewFor(reviews, null)).toBe(false);
    expect(hasPendingReviewFor(null, 'alice')).toBe(false);
  });
});

describe('groupByRound (Resolved tab)', () => {
  const c = (id: string, o: Record<string, unknown> = {}) => ({ id, author_username: 'alice', ...o });
  it('groups resolved comments by review, numbered over all reviews, newest first, loose ones last', () => {
    const r1a = c('a', { batch_id: 'b1', submitted_at: '2026-12-01T10:00:00Z', revision_number: 0, resolved_by_username: 'claude' });
    const r1b = c('b', { batch_id: 'b1', submitted_at: '2026-12-01T10:00:00Z', revision_number: 0, resolved_by_username: 'alice' });
    const r2 = c('c', { batch_id: 'b2', submitted_at: '2026-12-05T10:00:00Z', revision_number: 1, resolved_by_username: 'claude' });
    const r3open = c('d', { batch_id: 'b3', submitted_at: '2026-12-09T10:00:00Z', author_username: 'bob' });
    const loose = c('e', { resolved_by_username: 'alice' });
    const rounds = groupByRound([r1a, r1b, r2, r3open, loose], [r1a, r1b, r2, loose]);
    expect(rounds.map((g) => [g.n, g.comments.map((x) => x.id)])).toEqual([[2, ['c']], [1, ['a', 'b']], [null, ['e']]]);
    expect(rounds[1]).toMatchObject({ author: 'alice', version: 0, resolvedBy: ['claude', 'alice'], submittedAt: '2026-12-01T10:00:00Z' });
  });
});
