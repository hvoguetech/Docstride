'use client';

import { useState, useEffect } from 'react';
import { reviewsApi, type ReviewInboxItem } from '@/lib/api-client';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import {
  MessageSquare,
  Clock,
  FileText,
  Loader2,
  ArrowRight,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react';
import Link from 'next/link';

type ReviewStatus = ReviewInboxItem['status'];

function timeAgo(dateString: string): string {
  const date = new Date(dateString);
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  if (Number.isNaN(diffMs)) return '';
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `${diffDays}d ago`;
}

const STATUS_META: Record<
  ReviewStatus,
  { label: string; icon: typeof Clock; badge: string; dot: string }
> = {
  pending: {
    label: 'Pending',
    icon: Clock,
    badge: 'border-yellow-500/40 text-yellow-600 dark:text-yellow-400',
    dot: 'bg-yellow-100 dark:bg-yellow-900/30 text-yellow-600 dark:text-yellow-400',
  },
  changes_requested: {
    label: 'Changes requested',
    icon: AlertCircle,
    badge: 'border-red-500/40 text-red-600 dark:text-red-400',
    dot: 'bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400',
  },
  approved: {
    label: 'Approved',
    icon: CheckCircle2,
    badge: 'border-green-500/40 text-green-600 dark:text-green-400',
    dot: 'bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400',
  },
};

function ReviewRow({ review }: { review: ReviewInboxItem }) {
  const meta = STATUS_META[review.status] ?? STATUS_META.pending;
  const StatusIcon = meta.icon;

  return (
    <Card className="hover:shadow-md transition-shadow">
      <CardContent className="p-5">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center space-x-4 min-w-0">
            <div
              className={`flex-shrink-0 w-10 h-10 rounded-full flex items-center justify-center ${meta.dot}`}
            >
              <FileText className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h3 className="font-semibold truncate">{review.document_title}</h3>
              <div className="flex items-center flex-wrap gap-x-3 gap-y-1 mt-1">
                <span className="text-xs font-mono text-muted-foreground">
                  {review.owner}/{review.repo}
                </span>
                {review.requested_by && (
                  <div className="flex items-center space-x-1.5">
                    <Avatar className="h-4 w-4">
                      <AvatarFallback className="text-[8px]">
                        {review.requested_by.charAt(0).toUpperCase()}
                      </AvatarFallback>
                    </Avatar>
                    <span className="text-xs text-muted-foreground">
                      {review.requested_by}
                    </span>
                  </div>
                )}
                <span className="text-xs text-muted-foreground">
                  {timeAgo(review.requested_at)}
                </span>
                {review.revision_number != null && (
                  <span className="text-xs text-muted-foreground">
                    rev {review.revision_number}
                  </span>
                )}
                {review.open_comments > 0 && (
                  <span className="flex items-center text-xs text-muted-foreground">
                    <MessageSquare className="h-3 w-3 mr-1" />
                    {review.open_comments} open
                  </span>
                )}
                <Badge variant="outline" className={`text-xs ${meta.badge}`}>
                  <StatusIcon className="h-3 w-3 mr-1" />
                  {meta.label}
                </Badge>
              </div>
            </div>
          </div>
          <Link
            href={`/${review.owner}/${review.repo}/docs/${review.document_id}`}
            className="flex-shrink-0"
          >
            <Button size="sm" variant={review.status === 'pending' ? 'default' : 'outline'}>
              <ArrowRight className="h-3.5 w-3.5 mr-1.5" />
              {review.status === 'pending' ? 'Review' : 'View'}
            </Button>
          </Link>
        </div>
      </CardContent>
    </Card>
  );
}

function EmptyState({ message }: { message: string }) {
  return (
    <Card className="text-center py-12">
      <CardContent className="space-y-4">
        <MessageSquare className="h-12 w-12 text-muted-foreground mx-auto" />
        <div>
          <h3 className="text-lg font-semibold">Nothing here</h3>
          <p className="text-muted-foreground">{message}</p>
        </div>
      </CardContent>
    </Card>
  );
}

export default function ReviewsPage() {
  const [reviews, setReviews] = useState<ReviewInboxItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    reviewsApi
      .listMine()
      .then((data) => {
        if (!cancelled) setReviews(Array.isArray(data?.reviews) ? data.reviews : []);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message || 'Failed to load reviews');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const pending = reviews.filter((r) => r.status === 'pending');
  const changesRequested = reviews.filter((r) => r.status === 'changes_requested');
  const approved = reviews.filter((r) => r.status === 'approved');

  const tabs: { value: string; label: string; items: ReviewInboxItem[]; empty: string }[] = [
    { value: 'pending', label: `Pending (${pending.length})`, items: pending, empty: 'No specs are awaiting your review.' },
    {
      value: 'changes_requested',
      label: `Changes requested (${changesRequested.length})`,
      items: changesRequested,
      empty: 'You have not requested changes on any specs.',
    },
    { value: 'approved', label: `Approved (${approved.length})`, items: approved, empty: 'You have not approved any specs yet.' },
  ];

  return (
    <div className="container mx-auto px-4 py-6 space-y-6">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold flex items-center space-x-2">
          <MessageSquare className="h-6 w-6" />
          <span>Reviews</span>
        </h1>
        <p className="text-muted-foreground mt-1">
          Specs and documents assigned to you for review
        </p>
      </div>

      {loading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      )}

      {error && !loading && (
        <div className="rounded-md bg-red-50 dark:bg-red-950/30 p-4">
          <p className="text-sm text-red-700 dark:text-red-400">
            Failed to load reviews: {error}
          </p>
        </div>
      )}

      {!loading && !error && (
        <>
          {/* Stats */}
          <div className="grid gap-4 md:grid-cols-3">
            <Card>
              <CardContent className="p-6">
                <div className="flex items-center space-x-2">
                  <Clock className="h-4 w-4 text-yellow-500" />
                  <span className="text-sm font-medium">Pending</span>
                </div>
                <div className="text-2xl font-bold mt-2">{pending.length}</div>
                <p className="text-xs text-muted-foreground mt-1">awaiting your review</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-6">
                <div className="flex items-center space-x-2">
                  <AlertCircle className="h-4 w-4 text-red-500" />
                  <span className="text-sm font-medium">Changes requested</span>
                </div>
                <div className="text-2xl font-bold mt-2">{changesRequested.length}</div>
                <p className="text-xs text-muted-foreground mt-1">sent back for edits</p>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="p-6">
                <div className="flex items-center space-x-2">
                  <CheckCircle2 className="h-4 w-4 text-green-500" />
                  <span className="text-sm font-medium">Approved</span>
                </div>
                <div className="text-2xl font-bold mt-2">{approved.length}</div>
                <p className="text-xs text-muted-foreground mt-1">signed off by you</p>
              </CardContent>
            </Card>
          </div>

          {reviews.length === 0 ? (
            <EmptyState message="You are all caught up. New review requests will appear here." />
          ) : (
            <Tabs defaultValue="pending">
              <TabsList>
                {tabs.map((t) => (
                  <TabsTrigger key={t.value} value={t.value}>
                    {t.label}
                  </TabsTrigger>
                ))}
              </TabsList>
              {tabs.map((t) => (
                <TabsContent key={t.value} value={t.value} className="space-y-3">
                  {t.items.length === 0 ? (
                    <EmptyState message={t.empty} />
                  ) : (
                    t.items.map((review) => <ReviewRow key={review.id} review={review} />)
                  )}
                </TabsContent>
              ))}
            </Tabs>
          )}
        </>
      )}
    </div>
  );
}
