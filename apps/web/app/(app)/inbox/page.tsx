'use client';

import { useRouter } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Skeleton } from '@/components/ui/skeleton';
import { Inbox as InboxIcon, CheckCheck, AtSign } from 'lucide-react';
import { cn } from '@/lib/utils';

interface MentionItem {
  id: string;
  source_type: string;
  title: string;
  preview?: string | null;
  link: string | null;
  is_read: boolean;
  created_at: string;
  author_username: string | null;
  author_avatar_url: string | null;
}

interface InboxResponse {
  items: MentionItem[];
  unread_count: number;
}

const SOURCE_LABEL: Record<string, string> = {
  issue_comment: 'Issue comment',
  issue_body: 'Issue',
  doc_comment: 'Doc comment',
  spec_body: 'Spec',
};

export default function InboxPage() {
  const router = useRouter();
  const qc = useQueryClient();

  const { data, isLoading } = useQuery<InboxResponse>({
    queryKey: ['inbox'],
    queryFn: () => apiFetch('/me/mentions'),
  });

  const items = data?.items ?? [];
  const unread = data?.unread_count ?? 0;

  function refresh() {
    qc.invalidateQueries({ queryKey: ['inbox'] });
    qc.invalidateQueries({ queryKey: ['mentions-unread'] });
  }

  async function markRead(id: string) {
    await apiFetch(`/me/mentions/${id}/read`, { method: 'POST' }).catch(() => {});
    refresh();
  }

  async function markAllRead() {
    await apiFetch('/me/mentions/read-all', { method: 'POST' }).catch(() => {});
    refresh();
  }

  async function open(item: MentionItem) {
    if (!item.is_read) await markRead(item.id);
    if (item.link) router.push(item.link);
  }

  return (
    <div className="mx-auto max-w-3xl px-4 py-8">
      <div className="mb-6 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <InboxIcon className="h-6 w-6 text-muted-foreground" />
          <h1 className="text-2xl font-bold">Inbox</h1>
          {unread > 0 && (
            <span className="ml-1 rounded-full bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground">
              {unread} unread
            </span>
          )}
        </div>
        <Button variant="outline" size="sm" onClick={markAllRead} disabled={unread === 0}>
          <CheckCheck className="mr-1.5 h-4 w-4" />
          Mark all read
        </Button>
      </div>

      {isLoading ? (
        <div className="space-y-2">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full" />)}
        </div>
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 py-16 text-center text-muted-foreground">
            <AtSign className="h-8 w-8" />
            <p className="font-medium">No mentions yet</p>
            <p className="text-sm">When someone <code>@</code>-mentions you in a comment, issue, or spec, it shows up here.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-1.5">
          {items.map((item) => (
            <button
              key={item.id}
              onClick={() => open(item)}
              className={cn(
                'flex w-full items-start gap-3 rounded-lg border px-4 py-3 text-left transition-colors hover:bg-muted',
                item.is_read ? 'bg-background' : 'bg-primary/5 border-primary/20'
              )}
            >
              {!item.is_read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-primary" aria-label="unread" />}
              <Avatar className="h-8 w-8 shrink-0">
                {item.author_avatar_url && <AvatarImage src={item.author_avatar_url} alt={item.author_username ?? ''} />}
                <AvatarFallback>{(item.author_username ?? '?').slice(0, 2).toUpperCase()}</AvatarFallback>
              </Avatar>
              <div className="min-w-0 flex-1">
                <p className={cn('truncate text-sm', item.is_read ? 'text-foreground' : 'font-semibold')}>
                  <span className="text-muted-foreground">@{item.author_username ?? 'someone'}</span>{' '}
                  {item.title}
                </p>
                {item.preview && (
                  <p className="mt-0.5 line-clamp-2 text-sm text-muted-foreground">“{item.preview}”</p>
                )}
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {SOURCE_LABEL[item.source_type] ?? item.source_type} · {formatDateTime(new Date(item.created_at))}
                </p>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
