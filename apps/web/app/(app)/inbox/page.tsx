'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Skeleton } from '@/components/ui/skeleton';
import { Inbox as InboxIcon, CheckCheck, AtSign, ChevronRight, ChevronDown } from 'lucide-react';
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

// A conversation thread: mentions grouped by their target entity (issue / doc / chat), mirroring
// threaded comments. Single-mention threads render as a flat row; multi-mention ones collapse.
interface Thread {
  thread_key: string;
  title: string;
  link: string | null;
  source_type: string;
  latest_at: string;
  unread: number;
  count: number;
  items: MentionItem[];
}

interface InboxResponse {
  threads: Thread[];
  unread_count: number;
}

const SOURCE_LABEL: Record<string, string> = {
  issue_comment: 'Issue comment',
  issue_body: 'Issue',
  doc_comment: 'Doc comment',
  spec_body: 'Spec',
  doc_share: 'Shared doc',
  chat_ask: 'Chat',
};

export default function InboxPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const [expanded, setExpanded] = useState<Set<string>>(new Set());

  const { data, isLoading } = useQuery<InboxResponse>({
    queryKey: ['inbox'],
    queryFn: () => apiFetch('/me/mentions'),
  });

  const threads = data?.threads ?? [];
  const unread = data?.unread_count ?? 0;

  function refresh() {
    qc.invalidateQueries({ queryKey: ['inbox'] });
    qc.invalidateQueries({ queryKey: ['mentions-unread'] });
  }
  const toggle = (key: string) =>
    setExpanded((prev) => { const n = new Set(prev); n.has(key) ? n.delete(key) : n.add(key); return n; });

  async function markRead(id: string) {
    await apiFetch(`/me/mentions/${id}/read`, { method: 'POST' }).catch(() => {});
    refresh();
  }
  async function markThreadRead(t: Thread) {
    const ids = t.items.filter((i) => !i.is_read).map((i) => i.id);
    if (!ids.length) return;
    await apiFetch('/me/mentions/read', { method: 'POST', body: JSON.stringify({ ids }) }).catch(() => {});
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

  // One mention row (used for a single-mention thread and inside an expanded thread).
  const MentionRow = ({ item, nested }: { item: MentionItem; nested?: boolean }) => (
    <button
      onClick={() => open(item)}
      className={cn(
        'flex w-full items-start gap-3 text-left transition-colors hover:bg-muted',
        nested ? 'px-4 py-2.5' : 'rounded-lg border px-4 py-3',
        !nested && (item.is_read ? 'bg-background' : 'bg-primary/5 border-primary/20'),
      )}
    >
      {!item.is_read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-primary" aria-label="unread" />}
      {item.is_read && nested && <span className="mt-2 h-2 w-2 shrink-0" />}
      <Avatar className="h-7 w-7 shrink-0">
        {item.author_avatar_url && <AvatarImage src={item.author_avatar_url} alt={item.author_username ?? ''} />}
        <AvatarFallback>{(item.author_username ?? '?').slice(0, 2).toUpperCase()}</AvatarFallback>
      </Avatar>
      <div className="min-w-0 flex-1">
        <p className={cn('truncate text-sm', item.is_read ? 'text-foreground' : 'font-semibold')}>
          <span className="text-muted-foreground">@{item.author_username ?? 'someone'}</span> {item.title}
        </p>
        {item.preview && <p className="mt-0.5 line-clamp-2 text-sm text-muted-foreground">“{item.preview}”</p>}
        <p className="mt-0.5 text-xs text-muted-foreground">
          {SOURCE_LABEL[item.source_type] ?? item.source_type} · {formatDateTime(new Date(item.created_at))}
        </p>
      </div>
    </button>
  );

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
          <CheckCheck className="mr-1.5 h-4 w-4" /> Mark all read
        </Button>
      </div>

      {isLoading ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full" />)}</div>
      ) : threads.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 py-16 text-center text-muted-foreground">
            <AtSign className="h-8 w-8" />
            <p className="font-medium">No mentions yet</p>
            <p className="text-sm">When someone <code>@</code>-mentions you in a comment, issue, spec, or chat, it shows up here.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-1.5">
          {threads.map((t) => {
            // Single mention → flat row (no thread chrome).
            if (t.count <= 1 && t.items[0]) return <MentionRow key={t.thread_key} item={t.items[0]} />;
            const isOpen = expanded.has(t.thread_key);
            const latest = t.items[0];
            return (
              <div key={t.thread_key}
                className={cn('rounded-lg border', t.unread > 0 ? 'bg-primary/5 border-primary/20' : 'bg-background')}>
                <div className="flex w-full items-start gap-2 px-4 py-3">
                  <button onClick={() => toggle(t.thread_key)} className="mt-0.5 shrink-0 text-muted-foreground hover:text-foreground" aria-label={isOpen ? 'Collapse' : 'Expand'}>
                    {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                  </button>
                  <button onClick={() => toggle(t.thread_key)} className="flex min-w-0 flex-1 items-start gap-3 text-left">
                    {t.unread > 0 && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-primary" aria-label="unread" />}
                    <div className="min-w-0 flex-1">
                      <p className={cn('truncate text-sm', t.unread > 0 ? 'font-semibold' : 'text-foreground')}>{t.title}</p>
                      {latest?.preview && <p className="mt-0.5 line-clamp-1 text-sm text-muted-foreground">@{latest.author_username ?? 'someone'}: “{latest.preview}”</p>}
                      <p className="mt-0.5 text-xs text-muted-foreground">
                        {SOURCE_LABEL[t.source_type] ?? t.source_type} · {t.count} updates · {formatDateTime(new Date(t.latest_at))}
                      </p>
                    </div>
                    {t.unread > 0 && (
                      <span className="ml-1 shrink-0 rounded-full bg-primary px-1.5 py-0.5 text-[10px] font-semibold text-primary-foreground">{t.unread}</span>
                    )}
                  </button>
                  {t.unread > 0 && (
                    <button onClick={() => markThreadRead(t)} title="Mark this thread read"
                      className="mt-0.5 shrink-0 rounded p-1 text-muted-foreground hover:bg-background hover:text-foreground">
                      <CheckCheck className="h-4 w-4" />
                    </button>
                  )}
                </div>
                {isOpen && (
                  <div className="divide-y border-t">
                    {t.items.map((item) => <MentionRow key={item.id} item={item} nested />)}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
