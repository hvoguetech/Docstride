'use client';

/**
 * Review requests — the specs and documents routed to you for review, with their state. Shown inside
 * the Inbox (Inbox › Review requests, `/inbox?view=reviews`); the old /reviews page sends you there.
 * Same data and actions as before (Review / View opens the document); laid out in the Issues style:
 * a figure strip, state filters, then one bordered list.
 */

import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { Loader2, MessageSquare, Clock, FileText, ArrowRight, CheckCircle2, AlertCircle } from 'lucide-react';
import { reviewsApi, type ReviewInboxItem } from '@/lib/api-client';
import { cn } from '@/lib/utils';
import { RepoStats, RepoEmpty } from '@/components/shell/repo-page';

type ReviewStatus = ReviewInboxItem['status'];

function timeAgo(dateString: string): string {
  const diffMs = Date.now() - new Date(dateString).getTime();
  if (Number.isNaN(diffMs)) return '';
  const mins = Math.floor(diffMs / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

const STATUS_META: Record<ReviewStatus, { label: string; Icon: typeof Clock; pill: string; tone: string }> = {
  pending: {
    label: 'Pending', Icon: Clock,
    pill: 'border-yellow-500/40 text-yellow-700 dark:text-yellow-400', tone: 'text-yellow-600 dark:text-yellow-400',
  },
  changes_requested: {
    label: 'Changes requested', Icon: AlertCircle,
    pill: 'border-red-500/40 text-red-700 dark:text-red-400', tone: 'text-red-600 dark:text-red-400',
  },
  approved: {
    label: 'Approved', Icon: CheckCircle2,
    pill: 'border-green-500/40 text-green-700 dark:text-green-400', tone: 'text-green-600 dark:text-green-400',
  },
};

const FILTERS: { key: ReviewStatus; empty: string }[] = [
  { key: 'pending', empty: 'No specs are awaiting your review.' },
  { key: 'changes_requested', empty: 'You have not requested changes on any specs.' },
  { key: 'approved', empty: 'You have not approved any specs yet.' },
];

function ReviewRow({ review }: { review: ReviewInboxItem }) {
  const meta = STATUS_META[review.status] ?? STATUS_META.pending;
  const href = `/${review.owner}/${review.repo}/docs/${review.document_id}`;
  return (
    <div className="flex items-center gap-3.5 border-t border-border/70 px-3 py-2.5 transition-colors first:border-t-0 hover:bg-primary/[0.04]">
      <FileText aria-hidden className={cn('h-[18px] w-[18px] shrink-0', meta.tone)} />
      <div className="min-w-0 flex-1">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <Link href={href} className="min-w-0 truncate rounded-sm text-[14px] font-semibold leading-snug text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring">
            {review.document_title}
          </Link>
          <span className={cn('inline-flex h-[19px] shrink-0 items-center gap-1 rounded-full border px-2 text-[11px] font-semibold leading-none', meta.pill)}>
            <meta.Icon aria-hidden className="h-3 w-3" />
            {meta.label}
          </span>
        </div>
        <div className="mt-0.5 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-muted-foreground">
          <span className="font-mono">{review.owner}/{review.repo}</span>
          {review.requested_by && <><span aria-hidden>·</span><span>requested by {review.requested_by}</span></>}
          <span aria-hidden>·</span><span>{timeAgo(review.requested_at)}</span>
          {review.revision_number != null && <><span aria-hidden>·</span><span>rev {review.revision_number}</span></>}
          {review.open_comments > 0 && (
            <><span aria-hidden>·</span>
            <span className="inline-flex items-center gap-1"><MessageSquare aria-hidden className="h-3 w-3" />{review.open_comments} open</span></>
          )}
        </div>
      </div>
      <Link
        href={href}
        className={cn(
          'inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-[12.5px] font-semibold outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
          review.status === 'pending'
            ? 'bg-primary text-primary-foreground hover:bg-primary/90'
            : 'border border-border bg-card text-foreground/80 hover:bg-muted hover:text-foreground',
        )}
      >
        <ArrowRight aria-hidden className="h-3.5 w-3.5" />
        {review.status === 'pending' ? 'Review' : 'View'}
      </Link>
    </div>
  );
}

export function ReviewRequests() {
  const [reviews, setReviews] = useState<ReviewInboxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<ReviewStatus>('pending');

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    reviewsApi
      .listMine()
      .then((data) => { if (!cancelled) setReviews(Array.isArray(data?.reviews) ? data.reviews : []); })
      .catch((err) => { if (!cancelled) setError(err.message || 'Failed to load reviews'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, []);

  const by = (s: ReviewStatus) => reviews.filter((r) => r.status === s);
  const shown = by(filter);

  return (
    <div>
      <p className="mb-3 text-[12.5px] text-muted-foreground">Specs and documents assigned to you for review.</p>

      {loading ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          Failed to load reviews: {error}
        </p>
      ) : (
        <>
          <RepoStats
            items={[
              { label: 'Pending', value: by('pending').length, hint: 'awaiting your review', icon: Clock, tone: STATUS_META.pending.tone },
              { label: 'Changes requested', value: by('changes_requested').length, hint: 'sent back for edits', icon: AlertCircle, tone: STATUS_META.changes_requested.tone },
              { label: 'Approved', value: by('approved').length, hint: 'signed off by you', icon: CheckCircle2, tone: STATUS_META.approved.tone },
            ]}
          />

          {reviews.length === 0 ? (
            <RepoEmpty icon={MessageSquare} title="Nothing here">
              You are all caught up. New review requests will appear here.
            </RepoEmpty>
          ) : (
            <>
              {/* State filter — a pressed-in group, as on Issues. */}
              <div role="group" aria-label="Review state" className="inset-well mb-3 inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
                {FILTERS.map(({ key }) => {
                  const on = filter === key;
                  return (
                    <button
                      key={key}
                      type="button"
                      aria-pressed={on}
                      onClick={() => setFilter(key)}
                      className={cn(
                        'inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                        on ? 'inset-well-thumb text-foreground' : 'inset-well-item text-foreground/70',
                      )}
                    >
                      {STATUS_META[key].label}
                      <span className="text-[11px] font-semibold tabular-nums text-muted-foreground">{by(key).length}</span>
                    </button>
                  );
                })}
              </div>
              {shown.length === 0 ? (
                <RepoEmpty icon={MessageSquare} title="Nothing here">
                  {FILTERS.find((f) => f.key === filter)!.empty}
                </RepoEmpty>
              ) : (
                <div className="overflow-hidden rounded-xl border border-border">
                  {shown.map((review) => <ReviewRow key={review.id} review={review} />)}
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
