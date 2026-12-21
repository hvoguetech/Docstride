'use client';

// Inbox — reskinned to the redesign's two-pane layout (the design's "isInbox"): a grouped
// mention list (392px) on the left and a detail pane on the right that shows the linked
// source + the comment thread with reply. All existing behavior is preserved — mark read,
// mark all read, threaded (nested) replies, and opening the source page.

import { useEffect, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { toast } from 'sonner';
import { Textarea } from '@/components/ui/textarea';
import { Button } from '@/components/ui/button';
import { Avatar, AvatarFallback, AvatarImage } from '@/components/ui/avatar';
import { Skeleton } from '@/components/ui/skeleton';
import { CheckCheck, AtSign, ExternalLink, Loader2, Send, ArrowRight, Inbox as InboxIcon, Layers, CircleDot, MessageCircle, Activity } from 'lucide-react';
import Link from '@/components/app-link';
import { ReviewRequests } from '@/components/reviews/review-requests';
import { FleetView } from '../fleet/fleet-view';
import { NotificationBell } from '@/components/navigation/notification-bell';
import { cn } from '@/lib/utils';

interface MentionItem {
  id: string; source_type: string; title: string; preview?: string | null;
  link: string | null; is_read: boolean; created_at: string;
  author_username: string | null; author_avatar_url: string | null;
}
interface ThreadComment {
  id: string; parent_id: string | null; body: string;
  author_username: string | null; author_avatar_url: string | null;
  created_at: string | null; is_me: boolean;
}
interface InboxResponse { items: MentionItem[]; unread_count: number }

const SOURCE_LABEL: Record<string, string> = {
  issue_comment: 'Issue comment', issue_body: 'Issue', doc_comment: 'Doc comment',
  spec_body: 'Spec', doc_share: 'Shared doc', chat_ask: 'Chat',
};
const REPLIABLE = new Set(['doc_comment', 'issue_comment']);
// Real @-mentions (someone wrote @you in a comment or body). The rest of the feed — a shared doc, an
// "Ask" pull into a chat, an approval gate — reaches you without an @, so the Mentions tab leaves it out.
const AT_MENTION = new Set(['issue_comment', 'doc_comment', 'issue_body', 'spec_body']);
type View = 'all' | 'unread' | 'mentions' | 'reviews' | 'agents';

function initials(name: string | null) { return (name ?? '?').slice(0, 2).toUpperCase(); }

function timeAgo(iso: string) {
  const d = new Date(iso).getTime();
  const s = Math.max(1, Math.floor((Date.now() - d) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60); if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60); if (h < 24) return `${h}h`;
  const day = Math.floor(h / 24); if (day < 7) return `${day}d`;
  return `${Math.floor(day / 7)}w`;
}
function isToday(iso: string) {
  const d = new Date(iso); const n = new Date();
  return d.getFullYear() === n.getFullYear() && d.getMonth() === n.getMonth() && d.getDate() === n.getDate();
}

export default function InboxPage() {
  const router = useRouter();
  const qc = useQueryClient();
  const { data, isLoading } = useQuery<InboxResponse>({ queryKey: ['inbox'], queryFn: () => apiFetch('/me/mentions') });
  const items = data?.items ?? [];
  const unread = data?.unread_count ?? 0;

  // All / Unread — tabs under the headline, like Open / Closed on Issues.
  // Which list: the address (?view=unread / ?view=mentions), set by the page's left-hand navigation.
  const viewParam = useSearchParams()?.get('view');
  const view: View = viewParam === 'unread' || viewParam === 'mentions' || viewParam === 'reviews' || viewParam === 'agents' ? viewParam : 'all';
  // The item you're reading stays in the Unread list even though opening it marks it read.
  const [keepId, setKeepId] = useState<string | null>(null);
  // Switching lists starts the Unread list fresh.
  useEffect(() => { setKeepId(null); }, [view]);
  const mentions = items.filter((i) => AT_MENTION.has(i.source_type));
  const shown = view === 'unread'
    ? items.filter((i) => !i.is_read || i.id === keepId)
    : view === 'mentions' ? mentions : items;

  const [selectedId, setSelectedId] = useState<string | null>(null);
  // The reading pane always shows something from the current tab: switching tabs (or a list change)
  // moves the selection to the tab's first item when the selected one isn't in it.
  const shownIds = shown.map((i) => i.id).join(',');
  useEffect(() => {
    if (!selectedId || !shown.some((i) => i.id === selectedId)) setSelectedId(shown[0]?.id ?? null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownIds, selectedId]);
  const selected = shown.find((i) => i.id === selectedId) ?? null;

  function refresh() {
    qc.invalidateQueries({ queryKey: ['inbox'] });
    qc.invalidateQueries({ queryKey: ['mentions-unread'] });
  }
  async function markRead(id: string) {
    await apiFetch(`/me/mentions/${id}/read`, { method: 'POST' }).catch(() => {});
    refresh();
  }
  async function markAllRead() {
    setKeepId(null);
    await apiFetch('/me/mentions/read-all', { method: 'POST' }).catch(() => {});
    refresh();
  }
  function selectItem(item: MentionItem) {
    setSelectedId(item.id);
    setKeepId(item.id);
    if (!item.is_read) void markRead(item.id);
  }

  const today = shown.filter((i) => isToday(i.created_at));
  const earlier = shown.filter((i) => !isToday(i.created_at));

  return (
    <div className="flex h-full flex-col bg-card">
      {/* Headline — as on Issues: the title, how many are unread, and the inbox's actions (the
          notifications bell and Mark all read) on the right. */}
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <InboxIcon aria-hidden className="h-[18px] w-[18px] text-primary" />
          Inbox
        </h1>
        {/* Which list you're on — All / Unread / Mentions are in the page's own navigation on the left. */}
        {view !== 'all' && (
          <span className="text-[13px] font-medium text-muted-foreground">/ {view === 'unread' ? 'Unread' : view === 'mentions' ? 'Mentions' : view === 'reviews' ? 'Review requests' : 'Agent runs'}</span>
        )}
        <span className={cn(
          'inline-flex h-5 items-center rounded-full px-2 text-[11.5px] font-semibold',
          unread > 0 ? 'bg-primary/10 text-primary' : 'bg-foreground/[0.06] text-muted-foreground',
        )}>
          {unread > 0 ? `${unread} unread` : 'All caught up'}
        </span>
        <div className="ml-auto flex items-center gap-2">
          {/* Event notifications feed (assignments, locks, releases) — distinct from @mentions. */}
          <NotificationBell />
          <div className="inset-well inline-flex h-8 items-center rounded-[10px] p-0.5">
            <button
              type="button"
              onClick={markAllRead}
              disabled={unread === 0}
              className="inset-well-item inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium text-foreground/75 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-40"
            >
              <CheckCheck aria-hidden className="h-3.5 w-3.5" /> Mark all read
            </button>
          </div>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* Inbox views — a small navigation on the left, under the title bar. */}
        <nav aria-label="Inbox" className="flex w-[200px] shrink-0 flex-col gap-0.5 overflow-y-auto border-r border-border px-2 py-3">
          {[
            { href: '/inbox', label: 'All', Icon: Layers, active: view === 'all', count: isLoading ? null : items.length },
            { href: '/inbox?view=unread', label: 'Unread', Icon: CircleDot, active: view === 'unread', count: isLoading ? null : unread },
            { href: '/inbox?view=mentions', label: 'Mentions', Icon: AtSign, active: view === 'mentions', count: isLoading ? null : mentions.length },
          ].map(({ href, label, Icon, active, count }) => (
            <Link key={label} href={href} replace scroll={false} aria-current={active ? 'page' : undefined}
              className={cn(
                'flex h-8 items-center gap-2.5 rounded-[8px] px-2.5 text-[13px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                active ? 'bg-primary/10 text-primary' : 'text-foreground/75 hover:bg-muted hover:text-foreground',
              )}>
              <Icon aria-hidden className="h-4 w-4 shrink-0" />
              <span className="flex-1 truncate">{label}</span>
              {count != null && (
                <span className={cn('text-[11.5px] font-semibold tabular-nums', active ? 'text-primary' : 'text-muted-foreground')}>{count}</span>
              )}
            </Link>
          ))}
          <div aria-hidden className="mx-2.5 my-2 h-px bg-border" />
          {[
            // Both open here, in the Inbox, not as separate pages.
            { href: '/inbox?view=reviews', label: 'Review requests', Icon: MessageCircle, active: view === 'reviews' },
            { href: '/inbox?view=agents', label: 'Agent runs', Icon: Activity, active: view === 'agents' },
          ].map(({ href, label, Icon, active }) => (
            <Link key={href} href={href} aria-current={active ? 'page' : undefined}
              {...(href.startsWith('/inbox') ? { replace: true, scroll: false } : {})}
              className={cn(
                'flex h-8 items-center gap-2.5 rounded-[8px] px-2.5 text-[13px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                active ? 'bg-primary/10 text-primary' : 'text-foreground/75 hover:bg-muted hover:text-foreground',
              )}>
              <Icon aria-hidden className="h-4 w-4 shrink-0" />
              <span className="flex-1 truncate">{label}</span>
            </Link>
          ))}
        </nav>

        {view === 'reviews' || view === 'agents' ? (
          // Review requests / Agent runs, shown right here in the Inbox (not separate pages).
          <div className="min-w-0 flex-1 overflow-y-auto px-4 pb-6 pt-3">
            {view === 'reviews' ? <ReviewRequests /> : <FleetView />}
          </div>
        ) : (
        <>
        {/* List */}
        <div className="w-[392px] shrink-0 overflow-y-auto border-r border-border bg-card">
          {isLoading ? (
            <div className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full" />)}</div>
          ) : shown.length === 0 ? (
            <div className="flex flex-col items-center gap-2 px-6 py-16 text-center text-muted-foreground">
              <AtSign className="h-8 w-8" />
              <p className="font-medium">
                {items.length === 0 ? 'Nothing here yet' : view === 'unread' ? 'Nothing unread' : 'No mentions yet'}
              </p>
              <p className="text-sm">
                {items.length === 0 || view === 'mentions'
                  ? 'When someone @-mentions you, it shows up here.'
                  : 'You’re all caught up.'}
              </p>
            </div>
          ) : (
            <>
              {today.length > 0 && <ListGroup label="Today" items={today} selectedId={selectedId} onSelect={selectItem} />}
              {earlier.length > 0 && <ListGroup label="Earlier" items={earlier} selectedId={selectedId} onSelect={selectItem} />}
            </>
          )}
        </div>

        {/* Detail */}
        <div className="min-w-0 flex-1 overflow-y-auto bg-card">
          {selected ? (
            <InboxDetail key={selected.id} item={selected} onRefresh={refresh} onOpen={(l) => router.push(l)} />
          ) : (
            <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Select a notification.</div>
          )}
        </div>
        </>
        )}
      </div>
    </div>
  );
}

function ListGroup({ label, items, selectedId, onSelect }: {
  label: string; items: MentionItem[]; selectedId: string | null; onSelect: (i: MentionItem) => void;
}) {
  return (
    <>
      <div className="px-5 pb-1.5 pt-4 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">{label}</div>
      {items.map((item) => {
        const active = item.id === selectedId;
        return (
          <button
            key={item.id}
            onClick={() => onSelect(item)}
            className={cn(
              'flex w-full gap-2.5 border-b border-border/60 px-5 py-[15px] text-left transition-colors',
              active ? 'border-l-2 border-l-primary bg-accent/60' : 'border-l-2 border-l-transparent hover:bg-muted/50',
              !item.is_read && !active && 'bg-primary/[.03]',
            )}
          >
            <Avatar className="h-[30px] w-[30px] shrink-0">
              {item.author_avatar_url && <AvatarImage src={item.author_avatar_url} alt={item.author_username ?? ''} />}
              <AvatarFallback className="text-[11px]">{initials(item.author_username)}</AvatarFallback>
            </Avatar>
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <span className="text-[13px] font-semibold">{item.author_username ?? 'Someone'}</span>
                <span className="ml-auto text-[11px] text-muted-foreground">{timeAgo(item.created_at)}</span>
              </div>
              <div className="mt-[3px] truncate text-[12.5px] font-medium">{item.title}</div>
              {item.preview && <div className="mt-0.5 truncate text-[12.5px] leading-[18px] text-muted-foreground">{item.preview}</div>}
            </div>
            {!item.is_read && <span className="mt-[11px] h-[7px] w-[7px] shrink-0 rounded-full bg-primary" />}
          </button>
        );
      })}
    </>
  );
}

function InboxDetail({ item, onRefresh, onOpen }: {
  item: MentionItem; onRefresh: () => void; onOpen: (link: string) => void;
}) {
  const threaded = REPLIABLE.has(item.source_type);
  const [thread, setThread] = useState<ThreadComment[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [reply, setReply] = useState('');
  const [sending, setSending] = useState(false);
  const [replyTo, setReplyTo] = useState<string | null>(null);

  async function loadThread() {
    setLoading(true);
    try {
      const r = await apiFetch<{ comments: ThreadComment[] }>(`/me/mentions/${item.id}/thread`);
      setThread(r.comments ?? []);
    } catch { setThread([]); } finally { setLoading(false); }
  }
  useEffect(() => { if (threaded) void loadThread(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [item.id]);

  function openReply(target: string) { setReplyTo(target); setReply(''); }
  async function send() {
    const body = reply.trim();
    if (!body || !replyTo || sending) return;
    setSending(true);
    try {
      const parent_id = replyTo === 'ROOT' ? undefined : replyTo;
      await apiFetch(`/me/mentions/${item.id}/reply`, { method: 'POST', body: JSON.stringify({ body, parent_id }) });
      setReply(''); setReplyTo(null);
      await loadThread();
      onRefresh();
    } catch (e: any) { toast.error(e?.message || 'Could not send the reply'); }
    finally { setSending(false); }
  }

  const all = thread ?? [];
  const ids = new Set(all.map((c) => c.id));
  const parentOf = (c: ThreadComment) => (c.parent_id && ids.has(c.parent_id) ? c.parent_id : null);
  const childrenOf = (pid: string | null) => all.filter((c) => parentOf(c) === pid);

  const renderReplyBox = () => (
    <div className="mt-2 flex items-end gap-2">
      <Textarea value={reply} onChange={(e) => setReply(e.target.value)} autoFocus rows={2} placeholder="Reply…"
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void send(); } }}
        className="min-h-[38px] flex-1 resize-none text-sm" />
      <Button size="sm" onClick={send} disabled={!reply.trim() || sending} className="gap-1">
        {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />} Reply
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setReplyTo(null)} disabled={sending}>Cancel</Button>
    </div>
  );
  const renderNode = (c: ThreadComment, depth: number): React.ReactElement => (
    <div key={c.id} className={cn('mt-3', depth > 0 && 'border-l border-border pl-3')}>
      <div className="flex items-start gap-2.5">
        <Avatar className="h-6 w-6 shrink-0">
          {c.author_avatar_url && <AvatarImage src={c.author_avatar_url} alt={c.author_username ?? ''} />}
          <AvatarFallback className="text-[10px]">{initials(c.author_username)}</AvatarFallback>
        </Avatar>
        <div className="min-w-0 flex-1">
          <p className="text-xs text-muted-foreground">
            <span className="font-medium text-foreground">{c.is_me ? 'You' : `@${c.author_username ?? 'someone'}`}</span>
            {c.created_at ? ` · ${formatDateTime(new Date(c.created_at))}` : ''}
          </p>
          <p className="whitespace-pre-wrap text-sm">{c.body}</p>
          <button onClick={() => openReply(c.id)} className="mt-0.5 text-xs font-medium text-primary hover:underline">Reply</button>
        </div>
      </div>
      {replyTo === c.id && renderReplyBox()}
      {childrenOf(c.id).map((ch) => renderNode(ch, depth + 1))}
    </div>
  );

  return (
    <div className="mx-auto max-w-[660px] px-6 py-6">
      {/* Source card */}
      {item.link && (
        <button
          onClick={() => onOpen(item.link!)}
          className="mb-4 flex w-full items-center gap-3 rounded-[12px] border border-border bg-card px-3.5 py-3 text-left"
        >
          <div className="min-w-0 flex-1">
            <div className="truncate text-[13.5px] font-semibold">{item.title}</div>
            <div className="mt-0.5 truncate text-[11.5px] text-muted-foreground">
              {SOURCE_LABEL[item.source_type] ?? item.source_type}
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 text-[12.5px] font-semibold text-primary">Open <ArrowRight className="h-3.5 w-3.5" /></span>
        </button>
      )}

      <div className="rounded-[14px] border border-border bg-card p-5">
        {!threaded ? (
          <div className="flex items-start gap-3">
            <Avatar className="h-8 w-8 shrink-0">
              {item.author_avatar_url && <AvatarImage src={item.author_avatar_url} alt={item.author_username ?? ''} />}
              <AvatarFallback className="text-[11px]">{initials(item.author_username)}</AvatarFallback>
            </Avatar>
            <div className="min-w-0">
              <p className="text-sm"><span className="font-semibold">@{item.author_username ?? 'someone'}</span> {item.title}</p>
              {item.preview && <p className="mt-1 text-sm text-muted-foreground">“{item.preview}”</p>}
              <p className="mt-1 text-xs text-muted-foreground">{formatDateTime(new Date(item.created_at))}</p>
              {item.link && (
                <Button variant="outline" size="sm" className="mt-3 gap-1.5" onClick={() => onOpen(item.link!)}>
                  <ExternalLink className="h-3.5 w-3.5" /> Open
                </Button>
              )}
            </div>
          </div>
        ) : loading ? (
          <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : (
          <>
            {childrenOf(null).length > 0
              ? childrenOf(null).map((c) => renderNode(c, 0))
              : <p className="text-sm text-muted-foreground">No comments in this thread.</p>}
            <div className="mt-4 border-t border-border pt-3">
              {replyTo === 'ROOT'
                ? renderReplyBox()
                : <button onClick={() => openReply('ROOT')} className="text-xs font-medium text-primary hover:underline">Reply to thread</button>}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
