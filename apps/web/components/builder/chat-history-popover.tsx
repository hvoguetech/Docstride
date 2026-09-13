'use client';

/**
 * ChatHistoryPopover — a compact "History" button + popover listing this workspace's chat sessions,
 * newest first, with a "New chat" action. It's the small-popup replacement for the old /builder
 * chat-history rail (BuilderLibrary), shared by BOTH AI surfaces:
 *   • the top-bar Assistant (AskPanel) — general chats (no bound document);
 *   • a document's editor AI (WorkspaceDocChat) — that document's chats (`scopeDocId`).
 *
 * Selecting a session hands its id back via `onSelect`; "New chat" creates one (bound to `scopeDocId`
 * when given) via `onNew`. The list is fetched only while the popover is open.
 */

import { useMemo, useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Popover, PopoverTrigger, PopoverContent } from '@/components/ui/popover';
import { relativeTime } from '@/lib/relative-time';
import { cn } from '@/lib/utils';
import { History, Plus, MessageSquare, Loader2 } from 'lucide-react';

interface SessionRow {
  id: string;
  title?: string | null;
  document_id?: string | null;
  last_message?: string | null;
  updated_at?: string | null;
  message_count?: number | null;
}

export function ChatHistoryPopover({
  slug, scopeDocId = null, activeSessionId, onSelect, onNew, busy = false,
}: {
  slug: string;
  // When set, only chats bound to THIS document are shown (the document AI); otherwise general chats.
  scopeDocId?: string | null;
  activeSessionId?: string | null;
  onSelect: (sessionId: string) => void;
  onNew: () => void;
  busy?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const { data, isLoading } = useApiQuery<{ sessions: SessionRow[] }>(
    ['chat-sessions', slug, open ? 'open' : 'closed'],
    open && slug ? `/workspaces/${slug}/chat-sessions` : null,
  );

  const sessions = useMemo(() => {
    const all = data?.sessions ?? [];
    return all.filter((s) => (scopeDocId ? s.document_id === scopeDocId : !s.document_id));
  }, [data, scopeDocId]);

  const label = (s: SessionRow) =>
    (s.title || s.last_message || 'New chat').replace(/\s+/g, ' ').trim().slice(0, 60) || 'New chat';

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm" className="h-8 gap-1.5 px-2 text-muted-foreground hover:text-foreground"
          title="Chat history">
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <History className="h-3.5 w-3.5" />}
          <span className="text-[12px]">History</span>
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" sideOffset={6} className="w-[300px] p-0">
        <button type="button"
          onClick={() => { onNew(); setOpen(false); }}
          className="flex w-full items-center gap-2 border-b border-border px-3 py-2.5 text-left text-[13px] font-medium hover:bg-muted/60">
          <Plus className="h-4 w-4 text-primary" /> New chat
        </button>
        <div className="max-h-[320px] overflow-y-auto p-1">
          {isLoading ? (
            <div className="flex items-center justify-center py-6 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /></div>
          ) : sessions.length === 0 ? (
            <p className="px-2 py-6 text-center text-[12px] text-muted-foreground">No chats yet.</p>
          ) : (
            sessions.map((s) => (
              <button key={s.id} type="button"
                onClick={() => { onSelect(s.id); setOpen(false); }}
                className={cn('flex w-full items-start gap-2 rounded-md px-2 py-2 text-left transition-colors',
                  s.id === activeSessionId ? 'bg-accent text-accent-foreground' : 'hover:bg-muted/60')}>
                <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[12.5px] font-medium">{label(s)}</span>
                  <span className="mt-0.5 flex items-center gap-1.5 text-[10.5px] text-muted-foreground">
                    {s.updated_at && <span>{relativeTime(s.updated_at).rel}</span>}
                    {s.message_count ? <span>· {s.message_count} msg{s.message_count === 1 ? '' : 's'}</span> : null}
                  </span>
                </span>
              </button>
            ))
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
