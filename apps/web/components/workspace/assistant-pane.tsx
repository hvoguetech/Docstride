'use client';

import { useEffect, useRef, useState } from 'react';
import { Sparkles, Send, PanelRightClose, Loader2, FileText, CircleDot, X } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';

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

// A reference the user pulled in via the "#" picker: a spec (doc) or an issue.
type PRef = { kind: 'doc' | 'issue'; id?: string; ref?: string; label: string };
// A reference the backend resolved for a turn (shown under the reply).
type RRef = { kind: 'issue' | 'doc'; ref?: string; number?: number; id?: string; title?: string; resolved: boolean };
type Msg = { role: 'user' | 'assistant'; content: string; refs?: RRef[] };
type PItem = { kind: 'doc' | 'issue'; id?: string; ref?: string; label: string };

const HASH_CHAR = /[A-Za-z0-9._-]/;

// The "#..." token being typed at the caret (start index + query), or null.
function activeHash(value: string, caret: number): { start: number; query: string } | null {
  let i = caret - 1;
  while (i >= 0 && HASH_CHAR.test(value[i])) i--;
  if (i < 0 || value[i] !== '#') return null;
  const before = i === 0 ? '' : value[i - 1];
  if (before && /\w/.test(before)) return null; // not mid-word (e.g. abc#1)
  return { start: i, query: value.slice(i + 1, caret) };
}

/**
 * In-app assistant panel — a live, context-aware, read-only chat (atlas #253). Grounds each
 * turn in the current view (issue/run/note/tab). Typing "#" opens a picker of existing specs
 * (and issues by number) to pull in as extra context — resolved + injected server-side, reusing
 * the Spec Agent's reference machinery (#238). Read-only: it explains, never mutates.
 */
export function AssistantPane({
  owner,
  repo,
  pathname,
  onClose,
  seed,
}: {
  owner: string;
  repo: string;
  pathname: string;
  onClose: () => void;
  /** Prefill the message box (e.g. from a suggestion chip); bump `n` to prefill again. */
  seed?: { text: string; n: number };
}) {
  const ctx = deriveAssistantContext(pathname, repo);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [pendingRefs, setPendingRefs] = useState<PRef[]>([]);
  const scrollRef = useRef<HTMLDivElement>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);

  // "#" reference picker
  const [pickerOpen, setPickerOpen] = useState(false);
  const [pickerItems, setPickerItems] = useState<PItem[]>([]);
  const [pickerActive, setPickerActive] = useState(0);
  const hashStart = useRef(-1);
  const reqId = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // New view → fresh conversation + refs.
  useEffect(() => { setMessages([]); setInput(''); setPendingRefs([]); }, [ctx.kind, ctx.ref, ctx.id]);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, sending]);
  // A suggestion picked elsewhere on the page lands in the message box, ready to send or edit.
  useEffect(() => {
    if (!seed) return;
    setInput(seed.text);
    requestAnimationFrame(() => {
      const ta = taRef.current;
      if (ta) { ta.focus({ preventScroll: true }); ta.setSelectionRange(seed.text.length, seed.text.length); }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [seed?.n]);

  const closePicker = () => { setPickerOpen(false); setPickerItems([]); hashStart.current = -1; };

  const runPicker = (value: string, caret: number) => {
    const h = activeHash(value, caret);
    if (!h) { closePicker(); return; }
    hashStart.current = h.start;
    const id = ++reqId.current;
    apiFetch<{ documents: { id: string; title: string }[] }>(
      `/repos/${owner}/${repo}/documents?q=${encodeURIComponent(h.query)}`,
    )
      .then((res) => {
        if (id !== reqId.current) return;
        const specs: PItem[] = (res.documents || []).slice(0, 6).map((d) => ({
          kind: 'doc', id: d.id, label: d.title,
        }));
        // A numeric query also offers that issue directly.
        const items = /^\d+$/.test(h.query)
          ? [{ kind: 'issue' as const, ref: `#${h.query}`, label: `Issue #${h.query}` }, ...specs]
          : specs;
        setPickerItems(items);
        setPickerActive(0);
        setPickerOpen(items.length > 0);
      })
      .catch(() => { if (id === reqId.current) closePicker(); });
  };

  const debouncedPicker = (value: string, caret: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => runPicker(value, caret), 140);
  };

  const addRef = (it: PItem) => {
    const key = it.kind === 'doc' ? `doc:${it.id}` : `issue:${it.ref}`;
    setPendingRefs((prev) =>
      prev.some((r) => (r.kind === 'doc' ? `doc:${r.id}` : `issue:${r.ref}`) === key)
        ? prev
        : [...prev, { kind: it.kind, id: it.id, ref: it.ref, label: it.label }],
    );
    // Drop the "#query" fragment that triggered the picker.
    const el = taRef.current;
    const start = hashStart.current;
    if (el && start >= 0) {
      const caret = el.selectionStart ?? input.length;
      setInput(input.slice(0, start) + input.slice(caret));
    }
    closePicker();
    setTimeout(() => taRef.current?.focus(), 0);
  };

  const removeRef = (i: number) => setPendingRefs((prev) => prev.filter((_, idx) => idx !== i));

  const send = async () => {
    const text = input.trim();
    if ((!text && pendingRefs.length === 0) || sending) return;
    const next = [...messages, { role: 'user' as const, content: text }];
    setMessages(next);
    const refsToSend = pendingRefs.map((r) =>
      r.kind === 'doc' ? { kind: 'doc', id: r.id } : { kind: 'issue', ref: r.ref });
    setInput('');
    setPendingRefs([]);
    setSending(true);
    try {
      const res = await apiFetch<{ reply: string; enabled: boolean; context_label: string; resolved_refs?: RRef[] }>(
        `/repos/${owner}/${repo}/assistant/chat`,
        {
          method: 'POST',
          body: JSON.stringify({
            messages: next,
            context: { kind: ctx.kind, ref: ctx.ref, id: ctx.id, label: ctx.label },
            refs: refsToSend,
          }),
        },
      );
      setMessages((m) => [...m, { role: 'assistant', content: res.reply || '(no response)', refs: res.resolved_refs }]);
    } catch (e) {
      setMessages((m) => [...m, { role: 'assistant', content: `Sorry — the assistant hit an error. ${e instanceof Error ? e.message : ''}`.trim() }]);
    } finally {
      setSending(false);
    }
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (pickerOpen && pickerItems.length) {
      if (e.key === 'ArrowDown') { e.preventDefault(); setPickerActive((a) => (a + 1) % pickerItems.length); return; }
      if (e.key === 'ArrowUp') { e.preventDefault(); setPickerActive((a) => (a - 1 + pickerItems.length) % pickerItems.length); return; }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); e.stopPropagation(); addRef(pickerItems[pickerActive]); return; }
      if (e.key === 'Escape') { e.preventDefault(); closePicker(); return; }
    }
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
  };

  const onChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    debouncedPicker(e.target.value, e.target.selectionStart ?? e.target.value.length);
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
            Ask about <span className="font-medium">{ctx.label}</span>. Type{' '}
            <span className="font-mono">#</span> to reference a spec or issue. I explain and
            suggest — I don&apos;t make changes.
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'flex flex-col items-end' : 'flex flex-col items-start'}>
            <div
              className={cn(
                'max-w-[85%] whitespace-pre-wrap rounded-lg px-3 py-2 text-sm',
                m.role === 'user' ? 'bg-primary text-primary-foreground' : 'border bg-muted/40',
              )}
            >
              {m.content}
            </div>
            {m.refs && m.refs.length > 0 && (
              <div className="mt-1 flex flex-wrap items-center gap-1">
                <span className="text-[10px] text-muted-foreground">Referenced:</span>
                {m.refs.map((r, j) => (
                  <span key={j} className={cn(
                    'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px]',
                    r.resolved ? 'text-foreground' : 'text-muted-foreground line-through',
                  )}>
                    {r.kind === 'issue'
                      ? <><CircleDot className="h-3 w-3" /> {r.ref ?? `#${r.number}`}</>
                      : <><FileText className="h-3 w-3" /> {r.title ? r.title.slice(0, 24) : 'spec'}</>}
                  </span>
                ))}
              </div>
            )}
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
        {pendingRefs.length > 0 && (
          <div className="mb-2 flex flex-wrap gap-1">
            {pendingRefs.map((r, i) => (
              <span key={i} className="inline-flex items-center gap-1 rounded border bg-muted/40 px-1.5 py-0.5 text-xs">
                {r.kind === 'issue' ? <CircleDot className="h-3 w-3" /> : <FileText className="h-3 w-3" />}
                <span className="max-w-[140px] truncate">{r.label}</span>
                <button type="button" onClick={() => removeRef(i)} className="text-muted-foreground hover:text-foreground" title="Remove reference">
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        )}
        <div className="relative">
          <Textarea
            ref={taRef}
            value={input}
            onChange={onChange}
            onKeyDown={onKeyDown}
            onClick={(e) => runPicker(input, (e.target as HTMLTextAreaElement).selectionStart ?? input.length)}
            onBlur={() => setTimeout(closePicker, 150)}
            rows={2}
            placeholder="Ask about this page… (# to reference a spec/issue)"
            className="resize-none text-sm"
            disabled={sending}
          />
          {pickerOpen && pickerItems.length > 0 && (
            <div className="absolute bottom-full left-0 z-50 mb-1 max-h-56 w-full overflow-y-auto rounded-md border bg-popover shadow-md">
              {pickerItems.map((it, i) => (
                <button
                  type="button"
                  key={(it.kind === 'doc' ? it.id : it.ref) ?? i}
                  onMouseDown={(e) => { e.preventDefault(); addRef(it); }}
                  onMouseEnter={() => setPickerActive(i)}
                  className={cn(
                    'flex w-full items-center gap-2 px-3 py-1.5 text-left text-sm',
                    i === pickerActive ? 'bg-accent' : 'hover:bg-accent/50',
                  )}
                >
                  {it.kind === 'issue' ? <CircleDot className="h-3.5 w-3.5 shrink-0" /> : <FileText className="h-3.5 w-3.5 shrink-0" />}
                  <span className="truncate">{it.label}</span>
                </button>
              ))}
            </div>
          )}
        </div>
        <div className="mt-2 flex justify-end">
          <Button size="sm" onClick={send} disabled={sending || (!input.trim() && pendingRefs.length === 0)}>
            {sending ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Send className="mr-1.5 h-4 w-4" />}
            Send
          </Button>
        </div>
      </div>
    </div>
  );
}
