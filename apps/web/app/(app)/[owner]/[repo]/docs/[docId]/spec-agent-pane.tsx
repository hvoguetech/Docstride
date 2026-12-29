'use client';

import { useState, useRef, useEffect } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Sparkles, Send, Check, X, Lock, CircleDot, FileText, GitBranch } from 'lucide-react';
import { toast } from 'sonner';
import { issueHref } from '@/lib/issue-key';

// A reference the agent resolved from a turn (atlas #238): an issue #N or a spec.
type ResolvedRef = {
  kind: 'issue' | 'doc'; ref?: string; number?: number; id?: string;
  title?: string; resolved: boolean;
};
// A proposed edit the agent returned — a whole-spec rewrite (no title) or one section (title set).
// `current` is snapshotted at proposal time so its diff stays stable as later turns edit the doc.
type Proposal = { title?: string; content: string; current: string };
// Each turn lives IN the conversation; an assistant turn can carry the proposal it made (diff + Apply
// inline) and the refs it resolved, so nothing about a refine floats outside the thread.
type Msg = {
  role: 'user' | 'assistant';
  content: string;
  proposal?: Proposal | null;
  refs?: ResolvedRef[];
  applied?: boolean;
  dismissed?: boolean;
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
  owner, repo, docId, currentContent, isLocked, onApplied, seedReference,
}: {
  owner: string; repo: string; docId: string;
  currentContent: string; isLocked: boolean; onApplied: () => void;
  // "Add to chat" from the document: a selected quote to drop into the composer as a reference.
  seedReference?: { text: string; nonce: number } | null;
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState('');
  const [sending, setSending] = useState(false);
  const [applyingIdx, setApplyingIdx] = useState<number | null>(null);   // which turn's proposal is applying
  const [missing, setMissing] = useState<string[]>([]);   // required sections absent (per the type linter)
  // Open working draft on this spec — publish/discard it FROM the chat (the doc surface is status-only).
  const [draftInfo, setDraftInfo] = useState<{ num?: number; liveNum?: number } | null>(null);
  const [draftActing, setDraftActing] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);

  // "Add to chat": drop the selected doc text into the composer as a blockquote reference, then focus.
  const lastSeedNonce = useRef<number | null>(null);
  useEffect(() => {
    if (!seedReference || seedReference.nonce === lastSeedNonce.current) return;
    lastSeedNonce.current = seedReference.nonce;
    const quoted = seedReference.text.trim().replace(/\n+/g, ' ');
    if (!quoted) return;
    setInput((d) => (d.trim() ? d.replace(/\s*$/, '') + '\n\n' : '') + `> ${quoted}\n\n`);
    setTimeout(() => composerRef.current?.focus(), 0);
  }, [seedReference]);

  useEffect(() => {
    apiFetch<{ checked: boolean; missing?: string[] }>(`${base}/structure-lint`)
      .then((r) => { if (r?.checked) setMissing(r.missing || []); })
      .catch(() => { /* best-effort */ });
  }, [base]);

  const loadDraftInfo = async () => {
    try {
      const revs = await apiFetch<Array<{ revision_number: number; is_live?: boolean; is_draft?: boolean }>>(`${base}/revisions`);
      const draft = revs.find((r) => r.is_draft);
      const live = revs.find((r) => r.is_live);
      setDraftInfo(draft ? { num: draft.revision_number, liveNum: live?.revision_number } : null);
    } catch { setDraftInfo(null); }
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { loadDraftInfo(); }, [base]);

  const publishDraft = async () => {
    if (draftActing) return;
    setDraftActing(true);
    try {
      await apiFetch(`${base}/publish`, { method: 'POST' });
      setMessages((m) => [...m, { role: 'assistant', content: `✓ Published${draftInfo?.num ? ` v${draftInfo.num}` : ''} — it's now the live version.` }]);
      setDraftInfo(null); onApplied();
    } catch (e: any) { toast.error(e?.message || 'Publish failed'); }
    finally { setDraftActing(false); }
  };
  const discardDraft = async () => {
    if (draftActing) return;
    setDraftActing(true);
    try {
      await apiFetch(`${base}/draft`, { method: 'DELETE' });
      setMessages((m) => [...m, { role: 'assistant', content: 'Discarded the draft — the live version is unchanged.' }]);
      setDraftInfo(null); onApplied();
    } catch (e: any) { toast.error(e?.message || 'Discard failed'); }
    finally { setDraftActing(false); }
  };

  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, sending]);

  const send = async (override?: string, targetSection?: string) => {
    const text = (override ?? input).trim();
    if (!text || sending) return;
    const next: Msg[] = [...messages, { role: 'user', content: text }];
    setMessages(next); setInput(''); setSending(true);
    try {
      const r = await apiFetch<{ reply: string; proposed_content: string | null; enabled: boolean; resolved_refs?: ResolvedRef[]; proposed_section?: { title: string; content: string; current: string } | null }>(
        `${base}/agent/chat`, { method: 'POST', body: JSON.stringify({ messages: next.map((m) => ({ role: m.role, content: m.content })), target_section: targetSection || undefined }) });
      // Attach the proposal + refs to THIS assistant turn so they live in the thread (persist across
      // later turns) instead of a floating block that gets cleared on the next send.
      const proposal: Proposal | null = r.proposed_section
        ? { title: r.proposed_section.title, content: r.proposed_section.content, current: r.proposed_section.current }
        : (r.proposed_content ? { content: r.proposed_content, current: currentContent } : null);
      setMessages((m) => [...m, { role: 'assistant', content: r.reply, proposal, refs: r.resolved_refs || [] }]);
    } catch (e: any) {
      toast.error(e?.message || 'Agent request failed');
      setMessages((m) => [...m, { role: 'assistant', content: '(request failed)' }]);
    } finally { setSending(false); }
  };

  // Apply one turn's proposal as a new revision (whole spec, or just its section). Accountability: the
  // agent proposes IN the conversation, the human applies that specific turn.
  const applyProposal = async (idx: number) => {
    const p = messages[idx]?.proposal;
    if (!p || applyingIdx !== null) return;
    if (isLocked) { toast.error('Unlock the document before applying changes.'); return; }
    setApplyingIdx(idx);
    try {
      // Stage into the working DRAFT (draft:true) — the live version stays frozen until the human
      // publishes it from the doc surface, consistent with the Builder's /refine. Section proposals
      // splice into the draft head; a full-spec proposal stages as the draft.
      await apiFetch(`${base}/revisions`, {
        method: 'POST',
        body: JSON.stringify(p.title
          ? { section_title: p.title, section_content: p.content, draft: true }
          : { content_json: { type: 'doc', format: 'markdown', source: p.content }, content_html: p.content, content_text: p.content, summary: 'Applied Spec Agent suggestion', draft: true }),
      });
      toast.success(p.title ? `Saved “${p.title}” to the draft.` : 'Saved to the draft — publish it to go live.');
      if (p.title) setMissing((mm) => mm.filter((t) => t !== p.title));
      setMessages((m) => m.map((x, i) => (i === idx ? { ...x, applied: true } : x)));
      loadDraftInfo();   // surface Publish/Discard for the staged draft, in the chat
      onApplied();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to apply');
    } finally { setApplyingIdx(null); }
  };
  const dismissProposal = (idx: number) => setMessages((m) => m.map((x, i) => (i === idx ? { ...x, dismissed: true } : x)));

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

  // Suggested actions — rendered INSIDE the conversation (empty-state welcome + a trailing row after
  // the latest turn), not as a fixed footer toolbar, so they read as part of the thread.
  const suggestions = (
    <div className="flex flex-wrap gap-1">
      {missing.map((title) => (
        <button key={title} type="button" disabled={sending}
          onClick={() => void send(`Draft the "${title}" section for this spec with concrete, appropriate content.`, title)}
          title={`Draft the "${title}" section — the agent proposes just this section`}
          className="rounded-full border border-amber-500/40 px-2 py-0.5 text-[10px] text-amber-700 transition-colors hover:bg-amber-500/10 disabled:opacity-50 dark:text-amber-400">
          + {title}
        </button>
      ))}
      {QUICK_ASKS.map((q) => (
        <button key={q.label} type="button" disabled={sending} onClick={q.run}
          className="rounded-full border px-2 py-0.5 text-[10px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50">
          {q.label}
        </button>
      ))}
    </div>
  );

  const renderRefs = (rlist: ResolvedRef[]) => (
    <div className="flex flex-wrap items-center gap-1">
      <span className="text-[10px] text-muted-foreground">Referenced:</span>
      {rlist.map((rf, i) => {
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
            <Link key={i} href={issueHref(owner, repo, rf.number ?? '', rf.title)}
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
  );

  return (
    <div className="flex flex-col h-full">
      {/* 36px, border included: the same height as the document toolbar row beside it, so the lines meet. */}
      <div className="flex h-9 items-center gap-2 px-3 border-b shrink-0">
        <Sparkles className="h-4 w-4 text-primary" />
        <span className="text-sm font-medium">Spec Agent</span>
        <span className="text-[10px] text-muted-foreground ml-auto">proposes edits · you apply</span>
      </div>

      <div ref={scrollRef} className="flex-1 overflow-y-auto p-3 space-y-3">
        {messages.length === 0 && (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">
              Ask me to review or improve this spec — I&apos;ll propose changes you can apply right here in the chat. Try:
            </p>
            {suggestions}
          </div>
        )}

        {messages.map((m, i) => (
          <div key={i} className="space-y-1.5">
            <div className={m.role === 'user' ? 'text-right' : ''}>
              <div className={`inline-block max-w-[90%] rounded-lg px-3 py-2 text-xs whitespace-pre-wrap text-left ${
                m.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-muted'
              }`}>{m.content}</div>
            </div>

            {m.role === 'assistant' && m.refs && m.refs.length > 0 && renderRefs(m.refs)}

            {/* The refine RESPONSE lives inline on the turn that made it — diff + Apply, persisting in
                the thread. Apply/Dismiss resolve it in place (no floating block, no clearing on send). */}
            {m.role === 'assistant' && m.proposal && (
              m.dismissed ? (
                <div className="text-[10px] text-muted-foreground">Dismissed the proposed changes.</div>
              ) : m.applied ? (
                <div className="flex items-center gap-1 text-[10px] text-emerald-600 dark:text-emerald-400">
                  <Check className="h-3 w-3" /> Saved to the draft — publish it to go live.
                </div>
              ) : (
                <div className="rounded-lg border border-primary/30">
                  <div className="flex items-center justify-between px-2 py-1.5 border-b bg-primary/10 dark:bg-primary/15">
                    <span className="text-xs font-medium truncate">{m.proposal.title ? `Proposed · ${m.proposal.title}` : 'Proposed changes'}</span>
                    <div className="flex items-center gap-1 shrink-0">
                      <Button size="sm" className="h-6 text-[11px]" disabled={applyingIdx !== null || isLocked} onClick={() => applyProposal(i)}>
                        {applyingIdx === i ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : <Check className="h-3 w-3 mr-1" />}
                        Apply
                      </Button>
                      <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={() => dismissProposal(i)}>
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
                    {lineDiff(m.proposal.current, m.proposal.content).map((d, idx) => (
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
              )
            )}
          </div>
        ))}

        {sending && <div className="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 className="h-3 w-3 animate-spin" /> thinking…</div>}

        {/* Staged-draft follow-up, IN the chat: publish it live or discard it (doc surface is status-only). */}
        {draftInfo && (
          <div className="flex flex-wrap items-center gap-1.5 rounded-lg border bg-muted/40 px-2.5 py-2 text-[11px]">
            <GitBranch className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
            <span className="font-medium">Draft v{draftInfo.num} staged</span>
            <span className="text-muted-foreground">· live v{draftInfo.liveNum ?? '—'}</span>
            <div className="ml-auto flex items-center gap-1">
              <Button size="sm" className="h-6 text-[11px]" onClick={publishDraft} disabled={draftActing || isLocked}>
                {draftActing ? <Loader2 className="h-3 w-3 animate-spin mr-1" /> : <Check className="h-3 w-3 mr-1" />} Publish
              </Button>
              <Button size="sm" variant="ghost" className="h-6 text-[11px]" onClick={discardDraft} disabled={draftActing}>Discard</Button>
            </div>
          </div>
        )}

        {messages.length > 0 && !sending && (
          <div className="pt-1">
            <div className="mb-1 text-[10px] uppercase tracking-wide text-muted-foreground">Suggested</div>
            {suggestions}
          </div>
        )}
      </div>

      <div className="border-t p-2 shrink-0">
        <div className="flex items-end gap-1.5">
          <Textarea
            ref={composerRef}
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
