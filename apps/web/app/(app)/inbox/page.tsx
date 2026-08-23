'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { toast } from 'sonner';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Skeleton } from '@/components/ui/skeleton';
import { Inbox as InboxIcon, CheckCheck, AtSign, ChevronRight, ChevronDown, ExternalLink, Loader2, Send } from 'lucide-react';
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
interface ThreadComment {
  id: string;
  body: string;
  author_username: string | null;
  author_avatar_url: string | null;
  created_at: string | null;
  is_me: boolean;
}
interface InboxResponse { items: MentionItem[]; unread_count: number }

const SOURCE_LABEL: Record<string, string> = {
  issue_comment: 'Issue comment',
  issue_body: 'Issue',
  doc_comment: 'Doc comment',
  spec_body: 'Spec',
  doc_share: 'Shared doc',
  chat_ask: 'Chat',
};
// Mentions whose source is a comment thread → expandable to the conversation + reply.
const REPLIABLE = new Set(['doc_comment', 'issue_comment']);

function Initials({ name }: { name: string | null }) {
  return <AvatarFallback>{(name ?? '?').slice(0, 2).toUpperCase()}</AvatarFallback>;
}

function InboxItem({ item, onOpen, onMarkRead, onRefresh }: {
  item: MentionItem;
  onOpen: (i: MentionItem) => void;
  onMarkRead: (id: string) => void;
  onRefresh: () => void;
}) {
  const threaded = REPLIABLE.has(item.source_type);
  const [expanded, setExpanded] = useState(false);
  const [thread, setThread] = useState<ThreadComment[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [reply, setReply] = useState('');
  const [sending, setSending] = useState(false);

  async function loadThread() {
    setLoading(true);
    try {
      const r = await apiFetch<{ comments: ThreadComment[] }>(`/me/mentions/${item.id}/thread`);
      setThread(r.comments ?? []);
    } catch { setThread([]); } finally { setLoading(false); }
  }
  async function toggle() {
    const next = !expanded;
    setExpanded(next);
    if (next) {
      if (thread === null) await loadThread();
      if (!item.is_read) onMarkRead(item.id);   // opening the conversation = seen
    }
  }
  async function send() {
    const body = reply.trim();
    if (!body || sending) return;
    setSending(true);
    try {
      await apiFetch(`/me/mentions/${item.id}/reply`, { method: 'POST', body: JSON.stringify({ body }) });
      setReply('');
      await loadThread();
      onRefresh();   // reply marks the mention read → refresh the unread count
    } catch (e: any) { toast.error(e?.message || 'Could not send the reply'); }
    finally { setSending(false); }
  }

  return (
    <div className={cn('rounded-lg border', item.is_read ? 'bg-background' : 'bg-primary/5 border-primary/20')}>
      <div className="flex items-start gap-3 px-4 py-3">
        {threaded ? (
          <button onClick={toggle} className="mt-0.5 shrink-0 text-muted-foreground hover:text-foreground"
            aria-label={expanded ? 'Collapse thread' : 'Expand thread'}>
            {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </button>
        ) : <span className="w-4 shrink-0" />}
        {!item.is_read && <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-primary" aria-label="unread" />}
        <Avatar className="h-8 w-8 shrink-0">
          {item.author_avatar_url && <AvatarImage src={item.author_avatar_url} alt={item.author_username ?? ''} />}
          <Initials name={item.author_username} />
        </Avatar>
        {/* Clicking the body expands the conversation for a comment mention, else opens the source. */}
        <button onClick={() => (threaded ? toggle() : onOpen(item))} className="min-w-0 flex-1 text-left">
          <p className={cn('truncate text-sm', item.is_read ? 'text-foreground' : 'font-semibold')}>
            <span className="text-muted-foreground">@{item.author_username ?? 'someone'}</span> {item.title}
          </p>
          {item.preview && <p className="mt-0.5 line-clamp-2 text-sm text-muted-foreground">“{item.preview}”</p>}
          <p className="mt-0.5 text-xs text-muted-foreground">
            {SOURCE_LABEL[item.source_type] ?? item.source_type} · {formatDateTime(new Date(item.created_at))}
          </p>
        </button>
        {item.link && (
          <button onClick={() => onOpen(item)} title="Open the full page"
            className="mt-0.5 shrink-0 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
            <ExternalLink className="h-4 w-4" />
          </button>
        )}
      </div>

      {threaded && expanded && (
        <div className="border-t px-4 py-3">
          {loading ? (
            <div className="flex justify-center py-3"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
          ) : (
            <div className="space-y-3">
              {(thread ?? []).map((c) => (
                <div key={c.id} className="flex items-start gap-2">
                  <Avatar className="h-6 w-6 shrink-0">
                    {c.author_avatar_url && <AvatarImage src={c.author_avatar_url} alt={c.author_username ?? ''} />}
                    <Initials name={c.author_username} />
                  </Avatar>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-muted-foreground">
                      <span className="font-medium text-foreground">{c.is_me ? 'You' : `@${c.author_username ?? 'someone'}`}</span>
                      {c.created_at ? ` · ${formatDateTime(new Date(c.created_at))}` : ''}
                    </p>
                    <p className="whitespace-pre-wrap text-sm">{c.body}</p>
                  </div>
                </div>
              ))}
              {thread !== null && thread.length === 0 && (
                <p className="text-sm text-muted-foreground">No replies yet.</p>
              )}
              {/* Reply inline — a threaded reply on a doc comment, or a new comment on the issue. */}
              <div className="flex items-end gap-2 pt-1">
                <Textarea value={reply} onChange={(e) => setReply(e.target.value)}
                  placeholder="Reply…" rows={2}
                  onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } }}
                  className="min-h-[40px] flex-1 resize-none text-sm" />
                <Button size="sm" onClick={send} disabled={!reply.trim() || sending} className="gap-1">
                  {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Reply
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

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
          <CheckCheck className="mr-1.5 h-4 w-4" /> Mark all read
        </Button>
      </div>

      {isLoading ? (
        <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full" />)}</div>
      ) : items.length === 0 ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-2 py-16 text-center text-muted-foreground">
            <AtSign className="h-8 w-8" />
            <p className="font-medium">No mentions yet</p>
            <p className="text-sm">When someone <code>@</code>-mentions you in a comment, issue, spec, or chat, it shows up here.</p>
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-1.5">
          {items.map((item) => (
            <InboxItem key={item.id} item={item} onOpen={open} onMarkRead={markRead} onRefresh={refresh} />
          ))}
        </div>
      )}
    </div>
  );
}
