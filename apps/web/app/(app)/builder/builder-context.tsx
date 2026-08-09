'use client';

// "Context" tab — a single threaded "Ask about this spec" conversation (atlas #401 follow-up).
// ONE box, auto-routing by what you type:
//   • a question              → a grounded answer over the spec + its references + repo KB (cited)
//   • a #123 / commit / path  → traces that reference back to the issue + spec section it implements
// Multi-turn: the transcript persists per spec and each follow-up is sent the prior turns for context.
// (Replaces the former separate Locate box, Ask box, and List/Graph views.)

import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Loader2, Send, Sparkles, MessageSquare } from 'lucide-react';
import { TraceView, looksLikeRef, type TraceResult } from './builder-locate';

type Turn =
  | { id: string; role: 'user'; text: string }
  | { id: string; role: 'assistant'; kind: 'ask'; answer: string; citations: string[] }
  | { id: string; role: 'assistant'; kind: 'trace'; ref: string; trace: TraceResult }
  | { id: string; role: 'assistant'; kind: 'error'; text: string };

export function BuilderContext({ owner, repo, docId }: { owner: string; repo: string; docId?: string }) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const seq = useRef(0);
  const nextId = () => `t${seq.current++}`;

  // New spec → fresh conversation.
  useEffect(() => { setTurns([]); setQ(''); }, [docId]);

  // Keep the newest turn in view.
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [turns, busy]);

  const pushUser = (text: string) => setTurns((t) => [...t, { id: nextId(), role: 'user', text }]);

  async function doTrace(text: string) {
    try {
      const res = await apiFetch<TraceResult>(
        `/repos/${owner}/${repo}/reverse-lookup?ref=${encodeURIComponent(text)}`);
      setTurns((t) => [...t, { id: nextId(), role: 'assistant', kind: 'trace', ref: text, trace: res }]);
    } catch {
      setTurns((t) => [...t, {
        id: nextId(), role: 'assistant', kind: 'trace', ref: text,
        trace: { ref: text, kind: 'unknown', note: 'Lookup failed.', issues: [], code: [] },
      }]);
    }
  }

  async function doAsk(text: string) {
    // Send prior turns (bounded) so follow-ups resolve; the new question is sent separately.
    const history = turns.slice(-6).map((t) =>
      t.role === 'user'
        ? { role: 'user', content: t.text }
        : { role: 'assistant', content: t.kind === 'ask' ? t.answer : t.kind === 'trace' ? `Traced ${t.ref}` : t.text },
    );
    try {
      const res = await apiFetch<{ answer: string; citations: string[] }>(
        `/repos/${owner}/${repo}/documents/${docId}/ask`,
        { method: 'POST', body: JSON.stringify({ question: text, history }) },
      );
      setTurns((t) => [...t, { id: nextId(), role: 'assistant', kind: 'ask', answer: res.answer, citations: res.citations || [] }]);
    } catch (e: any) {
      setTurns((t) => [...t, { id: nextId(), role: 'assistant', kind: 'error', text: e?.message || 'Ask failed' }]);
    }
  }

  // forceAsk skips ref-routing — used by "search this as text instead" so a ref doesn't re-trace.
  async function submit(text: string, forceAsk = false) {
    const s = text.trim();
    if (!s || busy || !docId) return;
    pushUser(s);
    setBusy(true);
    try {
      if (!forceAsk && looksLikeRef(s)) await doTrace(s);
      else await doAsk(s);
    } finally { setBusy(false); }
  }

  function send() {
    const s = q.trim();
    if (!s) return;
    setQ('');
    submit(s);
  }

  if (!docId) {
    return (
      <div className="text-sm text-muted-foreground">
        Select or generate a spec to ask about it — grounded in the spec, its references, and the repo
        knowledgebase. You can also paste a <span className="font-mono">#123</span>, a commit, or a file
        path to trace it back to the spec it came from.
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-[24rem] flex-col">
      <div ref={scrollRef} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto pr-1">
        {turns.length === 0 && !busy && (
          <div className="m-auto max-w-sm text-center text-sm text-muted-foreground">
            <Sparkles className="mx-auto mb-2 h-5 w-5 text-primary" />
            Ask anything about this spec — grounded in it, its references, and related issues (cited).
            <div className="mt-1 text-xs">Or paste <span className="font-mono">#123</span>, a commit, or a file path to trace it.</div>
          </div>
        )}

        {turns.map((t) => (
          t.role === 'user' ? (
            <div key={t.id} className="max-w-[85%] self-end rounded-lg bg-primary/10 px-3 py-2 text-sm">
              {t.text}
            </div>
          ) : t.kind === 'trace' ? (
            <div key={t.id} className="max-w-[92%] self-start rounded-lg border bg-muted/30 px-3 py-2">
              <TraceView owner={owner} repo={repo} res={t.trace} onSearchAsText={() => submit(t.ref, true)} />
            </div>
          ) : t.kind === 'error' ? (
            <div key={t.id} className="max-w-[92%] self-start rounded-lg bg-destructive/10 px-3 py-2 text-sm text-destructive">
              {t.text}
            </div>
          ) : (
            <div key={t.id} className="max-w-[92%] self-start rounded-lg bg-muted/40 px-3 py-2 text-sm">
              <div className="whitespace-pre-wrap">{t.answer}</div>
              {t.citations.length > 0 && (
                <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                  Sources: {t.citations.map((c) => (
                    <span key={c} className="rounded border bg-background px-1.5 py-0.5">{c}</span>
                  ))}
                </div>
              )}
            </div>
          )
        ))}

        {busy && (
          <div className="flex max-w-[92%] items-center gap-2 self-start rounded-lg bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Thinking…
          </div>
        )}
      </div>

      <div className="mt-3 flex items-center gap-2 border-t pt-3">
        <MessageSquare className="h-4 w-4 shrink-0 text-muted-foreground" />
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') send(); }}
          placeholder="Ask about this spec — or paste #123, a commit, or a file path…"
          className="h-9"
          disabled={busy}
        />
        <Button size="sm" onClick={send} disabled={busy || !q.trim()}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
        </Button>
      </div>
    </div>
  );
}
