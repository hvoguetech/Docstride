import { describe, expect, it } from 'vitest';
import { hasPendingReviewFor } from './document-view';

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
