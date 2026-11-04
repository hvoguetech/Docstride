'use client';

/**
 * AskPanel — the app-shell's global workspace assistant, a non-modal right slide-over (pivot),
 * opened from the top-bar Ask (Sparkles) button. It hosts the SAME session-based chat the rest of
 * the app uses (SessionChat), so it carries every feature the old standalone /builder page had —
 * the "+" menu (skills / files / connectors / docs), slash commands, and persistent conversations —
 * plus a History popover (top-right) to switch between past chats or start a new one.
 *
 * Scope: WORKSPACE-level chats (no bound document) — "assists with anything on this project". The
 * per-document editor AI is a separate, doc-bound instance of the same chat (see WorkspaceDocChat).
 *
 * Non-modal on purpose (no dimming overlay): the user keeps the page interactive underneath while
 * asking. Stays mounted in AppShell; the active chat resets when the workspace changes.
 */

import { useEffect, useState } from 'react';
import { Sparkles, X, Loader2, Plus } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { SessionChat } from '@/components/builder/session-chat';
import { ChatHistoryPopover } from '@/components/builder/chat-history-popover';

export function AskPanel({
  open,
  onClose,
  slug,
  workspaceName,
  seedPrompt,
}: {
  open: boolean;
  onClose: () => void;
  slug: string;
  workspaceName?: string;
  /** Pre-fill the composer (see lib/ask-events `openAsk(prompt)`). */
  seedPrompt?: { text: string; nonce: number } | null;
}) {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  // Fresh scope whenever the active workspace changes.
  useEffect(() => { setSessionId(null); }, [slug]);

  // On open (or after a workspace switch), land on the most recent GENERAL chat, creating one if the
  // workspace has none — so there's always a composer ready. Extra chats come from "New chat".
  useEffect(() => {
    if (!open || !slug || sessionId) return;
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const r = await apiFetch<{ sessions: { id: string; document_id?: string | null }[] }>(
          `/workspaces/${slug}/chat-sessions`);
        const general = (r?.sessions ?? []).filter((s) => !s.document_id);
        if (cancelled) return;
        if (general.length) { setSessionId(general[0].id); return; }
        const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`, { method: 'POST', body: '{}' });
        if (!cancelled) setSessionId(s.id);
      } catch { /* leave empty; the New-chat button recovers */ }
      finally { if (!cancelled) setLoading(false); }
    })();
    return () => { cancelled = true; };
  }, [open, slug, sessionId]);

  // Escape closes.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const newChat = async () => {
    if (!slug || busy) return;
    setBusy(true);
    try {
      const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`, { method: 'POST', body: '{}' });
      setSessionId(s.id);
    } catch { /* ignore */ }
    finally { setBusy(false); }
  };

  return (
    <aside
      aria-hidden={!open}
      className={cn(
        'fixed right-0 top-0 z-40 flex h-screen w-[400px] max-w-[92vw] flex-col border-l border-border bg-card shadow-xl transition-transform duration-300 ease-in-out',
        open ? 'translate-x-0' : 'pointer-events-none translate-x-full',
      )}
    >
      <div className="flex shrink-0 items-center gap-2 border-b border-border px-3.5 py-2.5">
        <Sparkles className="h-4 w-4 text-primary" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold text-foreground">Ask</div>
          {workspaceName && <div className="truncate text-[11px] text-muted-foreground">{workspaceName}</div>}
        </div>
        <ChatHistoryPopover slug={slug} activeSessionId={sessionId} onSelect={setSessionId} onNew={newChat} busy={busy} />
        <button
          onClick={onClose}
          className="flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground"
          title="Close (Esc)"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="relative min-h-0 flex-1">
        <div className="absolute inset-0 flex flex-col overflow-hidden">
          {loading ? (
            <div className="flex flex-1 items-center justify-center text-muted-foreground"><Loader2 className="h-5 w-5 animate-spin" /></div>
          ) : sessionId ? (
            <SessionChat slug={slug} sessionId={sessionId} seedPrompt={seedPrompt} />
          ) : (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
              <p className="text-sm text-muted-foreground">Ask about {workspaceName || 'this workspace'} — its repositories, specs and docs — or start something new.</p>
              <button onClick={newChat} disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-[13px] font-semibold text-primary-foreground hover:opacity-90 disabled:opacity-60">
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} New chat
              </button>
            </div>
          )}
        </div>
      </div>
    </aside>
  );
}
