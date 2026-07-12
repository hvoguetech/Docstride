'use client';

import { useEffect, useRef, useState } from 'react';
import { Sparkles, Send, PanelRightClose, Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';

// Human label for the tab the user is on, derived from the URL. Keep in sync with the repo
// nav tabs (and the backend assistant.TAB_LABELS).
const TAB_LABELS: Record<string, string> = {
  issues: 'Issues', runs: 'Runs', notes: 'Notes', board: 'Board', ci: 'CI',
  releases: 'Releases', automations: 'Automations', docs: 'Documents', rework: 'Rework',
  directions: 'Directions', groups: 'Groups', settings: 'Settings', specs: 'Specs',
};

type Ctx = { kind: string; ref?: string; id?: string; label: string };

// Turn the current path into an assistant context: the entity kind + ref/id the backend
// grounds its answer in, plus a display label for the chip.
export function deriveAssistantContext(pathname: string, repo: string): Ctx {
  const seg = (pathname || '').split('/').filter(Boolean); // [owner, repo, tab, rest?]
  const tab = seg[2];
  const rest = seg[3];
  if (!tab) return { kind: 'overview', label: `${repo} overview` };
  const label = TAB_LABELS[tab] || tab;
  if (tab === 'issues' && rest && /^\d+$/.test(rest)) return { kind: 'issue', ref: rest, label: `${label} · #${rest}` };
  if (tab === 'runs' && rest) return { kind: 'run', id: rest, label };
  if (tab === 'notes' && rest) return { kind: 'note', id: rest, label };
  if (rest) {
    let r = rest; try { r = decodeURIComponent(rest); } catch { /* keep raw */ }
    return { kind: tab, label: `${label} · ${r}` };
  }
  return { kind: tab, label };
}

type Msg = { role: 'user' | 'assistant'; content: string };

/**
 * In-app assistant panel — a live, context-aware, read-only chat. Shares the collapsible /
 * resizable right-pane layout with the Spec Agent so every repo tab has the same shell. Each
 * turn POSTs to /repos/{owner}/{repo}/assistant/chat with the current view's context; the
 * backend grounds the answer in that entity (issue/run/note/tab) and never mutates.
 */
export function AssistantPane({
  owner,
  repo,
  pathname,
  onClose,
}: {
  owner: string;
  repo: string;
  pathname: string;
  onClose: () => void;
}) {
  const ctx = deriveAssistantContext(pathname, repo);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  // New view → fresh conversation (the context changed).
  useEffect(() => { setMessages([]); setInput(''); }, [ctx.kind, ctx.ref, ctx.id]);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, sending]);

  const send = async () => {
    const text = input.trim();
    if (!text || sending) return;
    const next = [...messages, { role: 'user' as const, content: text }];
    setMessages(next);
    setInput('');
    setSending(true);
    try {
      const res = await apiFetch<{ reply: string; enabled: boolean; context_label: string }>(
        `/repos/${owner}/${repo}/assistant/chat`,
        {
          method: 'POST',
          body: JSON.stringify({
            messages: next,
            context: { kind: ctx.kind, ref: ctx.ref, id: ctx.id, label: ctx.label },
          }),
        },
      );
      setMessages((m) => [...m, { role: 'assistant', content: res.reply || '(no response)' }]);
    } catch (e) {
      setMessages((m) => [
        ...m,
        { role: 'assistant', content: `Sorry — the assistant hit an error. ${e instanceof Error ? e.message : ''}`.trim() },
      ]);
    } finally {
      setSending(false);
    }
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  return (
    <div className="flex h-full flex-col">
      <div className="flex shrink-0 items-center gap-2 border-b px-3 py-2">
        <Sparkles className="h-4 w-4 text-primary" />
        <div className="min-w-0 flex-1 truncate text-sm font-semibold">Assistant</div>
        <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={onClose} title="Hide assistant">
          <PanelRightClose className="h-4 w-4" />
        </Button>
      </div>

      <div ref={scrollRef} className="flex-1 space-y-3 overflow-y-auto p-3">
        <div className="rounded-md border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
          Context: <span className="font-medium text-foreground">{ctx.label}</span>
        </div>

        {messages.length === 0 && !sending && (
          <div className="rounded-md border border-dashed px-3 py-6 text-center text-sm text-muted-foreground">
            <Sparkles className="mx-auto mb-2 h-5 w-5 opacity-60" />
            Ask me about <span className="font-medium">{ctx.label}</span>. I can explain,
            summarize, and suggest next steps — I don&apos;t make changes.
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'flex justify-end' : 'flex justify-start'}>
            <div
              className={
                'max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-sm ' +
                (m.role === 'user' ? 'bg-primary text-primary-foreground' : 'border bg-muted/40')
              }
            >
              {m.content}
            </div>
          </div>
        ))}

        {sending && (
          <div className="flex justify-start">
            <div className="flex items-center gap-2 rounded-lg border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Thinking…
            </div>
          </div>
        )}
      </div>

      <div className="shrink-0 border-t p-3">
        <Textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          placeholder="Ask about this page…"
          className="resize-none text-sm"
          disabled={sending}
        />
        <div className="mt-2 flex justify-end">
          <Button size="sm" onClick={send} disabled={sending || !input.trim()}>
            {sending ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Send className="mr-1.5 h-4 w-4" />}
            Send
          </Button>
        </div>
      </div>
    </div>
  );
}
