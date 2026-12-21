'use client';

/**
 * NotificationsPopover — the top-bar Bell. Shows a small preview of unread notifications in a popover
 * (never navigates on its own); the full page opens from the Inbox nav in the rail, or the popover's
 * "Open inbox" footer. Reads the SAME mention feed as the Inbox page (`/me/mentions`) so the bell
 * badge, this preview, and the inbox always agree. Clicking an item marks it read and follows its link.
 */

import { useState } from 'react';
import Link from '@/components/app-link';
import { useRouter } from 'next/navigation';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Bell, ArrowRight, CheckCheck, AtSign } from 'lucide-react';

interface MentionItem {
  id: string; source_type: string; title: string; preview?: string | null;
  link: string | null; is_read: boolean; created_at: string;
  author_username: string | null; author_avatar_url: string | null;
}
interface InboxResponse { items: MentionItem[]; unread_count: number }

const SOURCE_LABEL: Record<string, string> = {
  issue_comment: 'Issue comment', issue_body: 'Issue', doc_comment: 'Doc comment',
  spec_body: 'Spec', doc_share: 'Shared doc', chat_ask: 'Chat',
};

function initials(name: string | null) { return (name ?? '?').slice(0, 2).toUpperCase(); }
function timeAgo(iso: string) {
  const s = Math.max(1, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60); if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60); if (h < 24) return `${h}h`;
  const d = Math.floor(h / 24); if (d < 7) return `${d}d`;
  return `${Math.floor(d / 7)}w`;
}

export function NotificationsPopover({ unread }: { unread: number }) {
  const router = useRouter();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);

  // Share the Inbox page's cache key so opening the bell warms the inbox (and vice versa). Only
  // fetched once opened, then kept fresh briefly.
  const { data, isLoading } = useQuery<InboxResponse>({
    queryKey: ['inbox'], queryFn: () => apiFetch('/me/mentions'),
    enabled: open, staleTime: 15_000, retry: false,
  });
  const items = data?.items ?? [];
  // The bell is an UNREAD preview (the full history — read included — is the Inbox page). Most-recent
  // first, capped.
  const preview = items
    .filter((i) => !i.is_read)
    .sort((a, b) => (b.created_at > a.created_at ? 1 : -1))
    .slice(0, 8);

  const openItem = (item: MentionItem) => {
    if (!item.is_read) {
      apiFetch(`/me/mentions/${item.id}/read`, { method: 'POST' }).catch(() => {});
      qc.invalidateQueries({ queryKey: ['mentions-unread'] });
      qc.invalidateQueries({ queryKey: ['inbox'] });
    }
    setOpen(false);
    if (item.link) router.push(item.link);
  };
  const markAllRead = () => {
    apiFetch('/me/mentions/read-all', { method: 'POST' }).catch(() => {});
    qc.invalidateQueries({ queryKey: ['mentions-unread'] });
    qc.invalidateQueries({ queryKey: ['inbox'] });
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          title="Notifications"
          className={cn('relative flex h-8 w-8 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground',
            open && 'bg-muted text-foreground')}
        >
          <Bell className="h-[18px] w-[18px]" />
          {unread > 0 && (
            <span className="absolute right-1 top-1 flex h-[15px] min-w-[15px] items-center justify-center rounded-full bg-primary px-1 text-[9.5px] font-bold text-primary-foreground ring-2 ring-background">
              {unread > 9 ? '9+' : unread}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={8} className="w-[360px] p-0">
        <div className="flex items-center gap-2 border-b border-border px-3.5 py-2.5">
          <span className="text-[13px] font-semibold">Notifications</span>
          {unread > 0 && <span className="rounded-full bg-primary/10 px-1.5 text-[11px] font-semibold text-primary">{unread}</span>}
          {unread > 0 && (
            <button onClick={markAllRead} className="ml-auto inline-flex items-center gap-1 text-[11.5px] font-medium text-muted-foreground hover:text-foreground">
              <CheckCheck className="h-3.5 w-3.5" /> Mark all read
            </button>
          )}
        </div>

        <div className="max-h-[380px] overflow-y-auto">
          {isLoading && !items.length ? (
            <div className="px-4 py-8 text-center text-[12.5px] text-muted-foreground">Loading…</div>
          ) : preview.length === 0 ? (
            <div className="px-4 py-10 text-center text-[12.5px] text-muted-foreground">
              <Bell className="mx-auto mb-2 h-6 w-6 opacity-40" /> You&apos;re all caught up.
            </div>
          ) : (
            preview.map((n, i) => (
              <button
                key={n.id}
                onClick={() => openItem(n)}
                className={cn('flex w-full items-start gap-2.5 px-3.5 py-2.5 text-left transition-colors hover:bg-muted/60',
                  i > 0 && 'border-t border-border/70', !n.is_read && 'bg-primary/[0.045]')}
              >
                <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-muted text-[9.5px] font-semibold text-foreground">
                  {n.author_username ? initials(n.author_username) : <AtSign className="h-3 w-3" />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-1.5">
                    <span className={cn('min-w-0 flex-1 truncate text-[12.5px]', !n.is_read ? 'font-semibold' : 'text-foreground/80')}>{n.title}</span>
                    <span className="shrink-0 text-[10.5px] text-muted-foreground">{timeAgo(n.created_at)}</span>
                  </span>
                  <span className="mt-0.5 block truncate text-[11.5px] text-muted-foreground">
                    {SOURCE_LABEL[n.source_type] ?? n.source_type}{n.preview ? ` · ${n.preview}` : ''}
                  </span>
                </span>
                {!n.is_read && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-primary" />}
              </button>
            ))
          )}
        </div>

        <Link
          href="/inbox"
          onClick={() => setOpen(false)}
          className="flex items-center justify-center gap-1.5 border-t border-border py-2.5 text-[12.5px] font-medium text-primary hover:bg-muted/60"
        >
          Open inbox <ArrowRight className="h-3.5 w-3.5" />
        </Link>
      </PopoverContent>
    </Popover>
  );
}
