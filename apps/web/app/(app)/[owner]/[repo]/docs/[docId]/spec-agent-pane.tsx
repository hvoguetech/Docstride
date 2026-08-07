'use client';

import { useState, useRef, useEffect } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Sparkles, Send, Check, X, Lock, CircleDot, FileText } from 'lucide-react';
import { toast } from 'sonner';

type Msg = { role: 'user' | 'assistant'; content: string };
// A reference the agent resolved from the last turn (atlas #238): an issue #N or a spec.
type ResolvedRef = {
  kind: 'issue' | 'doc'; ref?: string; number?: number; id?: string;
  title?: string; resolved: boolean;
};

// Minimal LCS line diff for the proposal preview.
type DLine = { t: 'same' | 'add' | 'del'; s: string };
function lineDiff(a0: string, b0: string): DLine[] {
  const a = (a0 || '').split('\n'), b = (b0 || '').split('\n');
  const n = a.length, m = b.length;
  const L: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DLine[] = []; let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ t: 'same', s: a[i] }); i++; j++; }
    else if (L[i + 1][j] >= L[i][j + 1]) { out.push({ t: 'del', s: a[i] }); i++; }
    else { out.push({ t: 'add', s: b[j] }); j++; }
  }
  while (i < n) out.push({ t: 'del', s: a[i++] });
  while (j < m) out.push({ t: 'add', s: b[j++] });
  return out;
}

/**
 * Spec Agent (Spec Workspace Phase 3). Chats over the spec; when it proposes a change
 * it returns the full revised spec, which we diff against the current content. The human
 * clicks Apply → a new revision is created (only when unlocked). Agent proposes, human
 * applies — accountability preserved.
 */
export function SpecAgentPane({
  owner, repo, docId, currentContent, isLocked, onApplied,
}: {
  owner: string; repo: string; docId: string;
  currentContent: string; isLocked: boolean; onApplied: () => void;
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [proposal, setProposal] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [refs, setRefs] = useState<ResolvedRef[]>([]);
  // Section-scoped proposal (atlas — Spec Agent §3): a diff to ONE section the caller targeted.
  const [proposedSection, setProposedSection] = useState<{ title: string; content: string; current: string } | null>(null);
  const [missing, setMissing] = useState<string[]>([]);   // required sections absent (per the type linter)
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    apiFetch<{ checked: boolean; missing?: string[] }>(`${base}/structure-lint`)
      .then((r) => { if (r?.checked) setMissing(r.missing || []); })
      .catch(() => { /* best-effort */ });
  }, [base]);

  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, proposal]);

  const send = async (override?: string, targetSection?: string) => {
    const text = (override ?? input).trim();
    if (!text || sending) return;
    const next = [...messages, { role: 'user' as const, content: text }];
    setMessages(next); setInput(''); setSending(true); setProposal(null); setProposedSection(null); setRefs([]);
    try {
      const r = await apiFetch<{ reply: string; proposed_content: string | null; enabled: boolean; resolved_refs?: ResolvedRef[]; proposed_section?: { title: string; content: string; current: string } | null }>(
        `${base}/agent/chat`, { method: 'POST', body: JSON.stringify({ messages: next, target_section: targetSection || undefined }) });
      setMessages((m) => [...m, { role: 'assistant', content: r.reply }]);
      if (r.proposed_section) setProposedSection(r.proposed_section);
      else if (r.proposed_content) setProposal(r.proposed_content);
      setRefs(r.resolved_refs || []);
    } catch (e: any) {
      toast.error(e?.message || 'Agent request failed');
      setMessages((m) => [...m, { role: 'assistant', content: '(request failed)' }]);
    } finally { setSending(false); }
  };

  const apply = async () => {
    if (!proposal) return;
    if (isLocked) { toast.error('Unlock the document before applying changes.'); return; }
    setApplying(true);
    try {
      await apiFetch(`${base}/revisions`, {
        method: 'POST',
        body: JSON.stringify({
          content_json: { type: 'doc', format: 'markdown', source: proposal },
          content_html: proposal,
          content_text: proposal,
          summary: 'Applied Spec Agent suggestion',
        }),
      });
      toast.success('Applied as a new revision.');
      setProposal(null);
      onApplied();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to apply');
    } finally { setApplying(false); }
  };

  const applySection = async () => {
    if (!proposedSection || applying) return;
    if (isLocked) { toast.error('Unlock the document before applying changes.'); return; }
    setApplying(true);
    try {
      await apiFetch(`${base}/revisions`, {
        method: 'POST',
        body: JSON.stringify({ section_title: proposedSection.title, section_content: proposedSection.content }),
      });
      toast.success(`Applied “${proposedSection.title}” as a new revision.`);
      setMissing((mm) => mm.filter((t) => t !== proposedSection.title));
      setProposedSection(null);
      onApplied();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to apply');
    } finally { setApplying(false); }
  };

  const quickAsk = (prompt: string) => { if (!sending) void send(prompt); };

  // "Fix missing sections" pulls the required-structure gaps from the per-type linter (structure-lint),
  // then asks the agent to fill them — tying the chat loop to the document type's structure.
  const fixMissingSections = async () => {
    if (sending) return;
    let missing: string[] = [];
    try {
      const r = await apiFetch<{ checked: boolean; missing?: string[] }>(`${base}/structure-lint`);
      if (r?.checked) missing = r.missing || [];
    } catch { /* best-effort — fall back to a generic structure ask */ }
    void send(missing.length
      ? `The document type requires these sections that are currently missing: ${missing.join(', ')}. Add each as a well-formed section with appropriate content for this spec; leave everything else intact.`
      : `Check this spec against its document type's required structure and add any missing required sections with appropriate content.`);
  };

  const QUICK_ASKS: { label: string; run: () => void }[] = [
    { label: 'Fix missing sections', run: fixMissingSections },
    { label: 'Make ACs testable', run: () => quickAsk('Rewrite the acceptance criteria so each is atomic, testable and unambiguous, preserving intent.') },
    { label: 'Tighten the goal', run: () => quickAsk('Tighten the goal/overview so it states the problem, the desired outcome and the scope crisply.') },
    { label: 'Add error handling', run: () => quickAsk('Add an error-handling / failure-modes section covering the key failure paths and expected behavior.') },
  ];

  const diff = proposal != null ? lineDiff(currentContent, proposal) : [];

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center gap-2 px-3 py-2 border-b shrink-0">
        <Sparkles className="h-4 w-4 text-primary" />
        <span className="text-sm font-medium">Spec Agent</span>
        <span className="text-[10px] text-muted-foreground ml-auto">proposes edits · you apply</span>
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && (
          <p className="text-xs text-muted-foreground">
            Ask me to review or improve this spec — e.g. “tighten the goal”, “add error-handling”,
            “make the acceptance criteria testable”. I'll propose changes you can apply.
          </p>
        )}
        {messages.map((m, i) => (
          <div key={i} className={m.role === 'user' ? 'text-right' : ''}>
            <div className={`inline-block max-w-[90%] rounded-lg px-3 py-2 text-xs whitespace-pre-wrap text-left ${
              m.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-muted'
            }`}>{m.content}</div>
          </div>
        ))}
        {sending && <div className="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 className="h-3 w-3 animate-spin" /> thinking…</div>}

        {proposal != null && (
          <div className="rounded-lg border border-primary/30">
            <div className="flex items-center justify-between px-2 py-1.5 border-b bg-primary/10 dark:bg-primary/15">
              <span className="text-xs font-medium">Proposed changes</span>
              <div className="flex items-center gap-1">
                <Button size="sm" className="h-6 text-[11px]" disabled={applying || isLocked} onClick={apply}>
                  {applying ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : <Check className="h-3 w-3 mr-1" />}
                  Apply
                </Button>
                <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={() => setProposal(null)}>
                  <X className="h-3 w-3" />
                </Button>
              </div>
            </div>
            {isLocked && (
              <div className="flex items-center gap-1 px-2 py-1 text-[10px] text-amber-600">
                <Lock className="h-3 w-3" /> Unlock the document to apply.
              </div>
            )}
            <pre className="max-h-64 overflow-auto text-[10px] font-mono leading-4 p-2">
              {diff.map((d, idx) => (
                <div key={idx} className={
                  d.t === 'add' ? 'bg-green-500/15 text-green-700 dark:text-green-400'
                  : d.t === 'del' ? 'bg-red-500/15 text-red-700 dark:text-red-400' : 'text-muted-foreground'
                }>
                  <span className="select-none opacity-60 mr-1">{d.t === 'add' ? '+' : d.t === 'del' ? '-' : ' '}</span>
                  {d.s || ' '}
                </div>
              ))}
            </pre>
          </div>
        )}

        {proposedSection != null && (
          <div className="rounded-lg border border-primary/30">
            <div className="flex items-center justify-between px-2 py-1.5 border-b bg-primary/10 dark:bg-primary/15">
              <span className="text-xs font-medium truncate">Proposed · {proposedSection.title}</span>
              <div className="flex items-center gap-1 shrink-0">
                <Button size="sm" className="h-6 text-[11px]" disabled={applying || isLocked} onClick={applySection}>
                  {applying ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : <Check className="h-3 w-3 mr-1" />}
                  Apply
                </Button>
                <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={() => setProposedSection(null)}>
                  <X className="h-3 w-3" />
                </Button>
              </div>
            </div>
            {isLocked && (
              <div className="flex items-center gap-1 px-2 py-1 text-[10px] text-amber-600">
                <Lock className="h-3 w-3" /> Unlock the document to apply.
              </div>
            )}
            <pre className="max-h-64 overflow-auto text-[10px] font-mono leading-4 p-2">
              {lineDiff(proposedSection.current, proposedSection.content).map((d, idx) => (
                <div key={idx} className={
                  d.t === 'add' ? 'bg-green-500/15 text-green-700 dark:text-green-400'
                  : d.t === 'del' ? 'bg-red-500/15 text-red-700 dark:text-red-400' : 'text-muted-foreground'
                }>
                  <span className="select-none opacity-60 mr-1">{d.t === 'add' ? '+' : d.t === 'del' ? '-' : ' '}</span>
                  {d.s || ' '}
                </div>
              ))}
            </pre>
          </div>
        )}
      </div>

      <div className="border-t p-2 shrink-0">
        {refs.length > 0 && (
          <div className="mb-1.5 flex flex-wrap items-center gap-1">
            <span className="text-[10px] text-muted-foreground">Referenced:</span>
            {refs.map((rf, i) => {
              const cls = 'inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px]';
              if (!rf.resolved) {
                return (
                  <span key={i} className={`${cls} text-muted-foreground line-through`} title="Not found in this repo">
                    {rf.kind === 'issue' ? rf.ref : 'spec'} (not found)
                  </span>
                );
              }
              if (rf.kind === 'issue') {
                return (
                  <Link key={i} href={`/${owner}/${repo}/issues/${rf.number}`}
                        className={`${cls} text-muted-foreground hover:bg-muted hover:text-foreground`}>
                    <CircleDot className="h-3 w-3" /> #{rf.number}
                  </Link>
                );
              }
              return (
                <Link key={i} href={`/${owner}/${repo}/docs/${rf.id}`}
                      className={`${cls} text-muted-foreground hover:bg-muted hover:text-foreground`}>
                  <FileText className="h-3 w-3" /> {rf.title || 'spec'}
                </Link>
              );
            })}
          </div>
        )}
        {missing.length > 0 && (
          <div className="mb-1.5 flex flex-wrap items-center gap-1">
            <span className="text-[10px] text-muted-foreground">Add section:</span>
            {missing.map((title) => (
              <button
                key={title}
                type="button"
                disabled={sending}
                onClick={() => void send(`Draft the "${title}" section for this spec with concrete, appropriate content.`, title)}
                title={`Draft the "${title}" section — the agent proposes just this section`}
                className="rounded-full border border-amber-500/40 px-2 py-0.5 text-[10px] text-amber-700 transition-colors hover:bg-amber-500/10 disabled:opacity-50 dark:text-amber-400"
              >
                + {title}
              </button>
            ))}
          </div>
        )}
        <div className="mb-1.5 flex flex-wrap gap-1">
          {QUICK_ASKS.map((q) => (
            <button
              key={q.label}
              type="button"
              disabled={sending}
              onClick={q.run}
              className="rounded-full border px-2 py-0.5 text-[10px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
            >
              {q.label}
            </button>
          ))}
        </div>
        <div className="flex items-end gap-1.5">
          <Textarea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); send(); } }}
            placeholder="Ask the agent… reference an issue with #123 to pull it in (⌘/Ctrl+Enter)"
            className="min-h-[44px] max-h-32 text-xs resize-none"
          />
          <Button size="sm" className="h-9 shrink-0" disabled={sending || !input.trim()} onClick={() => send()}>
            <Send className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
