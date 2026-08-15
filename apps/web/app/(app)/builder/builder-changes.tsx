'use client';

/**
 * BuilderChanges (SpecOps, atlas #608) — the "Changes" tab for the active spec. Capture a change
 * signal, and the server runs Impact Analysis (which ACs/sections it affects, with severity +
 * rationale). The PM reviews an impact graph instead of rereading the PRD. P2 (#609) will turn an
 * impact report into a proposed spec revision.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { lineDiff } from '@/lib/line-diff';
import { Loader2, Zap, Plus, X, HelpCircle } from 'lucide-react';

interface SectionEdit { section_title: string; old_content: string; new_content: string }
interface ImpactItem { target_type: string; target_id: string; target_ref: string; severity: string; rationale: string }
interface Impact { affected: ImpactItem[]; summary?: string | null; analyzed?: boolean }
interface Proposal { addendum?: string | null; summary?: string | null; edits?: SectionEdit[];
  revised_body?: string | null; source?: string | null; command?: string | null }

/** Old→new line diff for one section (reuses the app's lineDiff). */
function DiffBlock({ oldText, newText }: { oldText: string; newText: string }) {
  const lines = lineDiff(oldText || '', newText || '');
  return (
    <pre className="max-h-64 overflow-auto rounded border font-mono text-xs leading-relaxed">
      {lines.map((l, i) => (
        <div key={i} className={
          l.t === 'add' ? 'bg-emerald-50 px-2 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200'
          : l.t === 'del' ? 'bg-red-50 px-2 text-red-800 dark:bg-red-950/40 dark:text-red-200'
          : 'px-2 text-muted-foreground'}>
          <span className="select-none opacity-50">{l.t === 'add' ? '+ ' : l.t === 'del' ? '- ' : '  '}</span>{l.s || ' '}
        </div>
      ))}
    </pre>
  );
}
interface Change {
  id: string; ref?: string | null; title?: string | null; source?: string | null;
  source_document_id?: string | null; status: string; impact?: Impact | null;
  proposal?: Proposal | null; decision_id?: string | null; created_at?: string | null;
  document_id?: string; document_title?: string | null;   // set by the workspace digest
}

const STATUS_LABEL: Record<string, string> = {
  impact_required: 'needs review', analyzed: 'analyzed', applied: 'applied', dismissed: 'dismissed',
};

const SEV_CLS: Record<string, string> = {
  high: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-200',
  medium: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  low: 'bg-muted text-muted-foreground',
};

interface Readiness {
  objective: {
    ac: { met: number; total: number; pct: number | null };
    assumptions: { total: number; unvalidated: number; validated: number; at_risk: number; invalidated: number };
    open_questions?: { total: number; unknown: number; needs_decision: number; inferred: number; known: number };
    open_changes: number; blockers: number;
  };
  assessment: { dimensions?: Record<string, { score: number | null; note: string }>; summary?: string | null } | null;
}
const DIM_LABEL: Record<string, string> = {
  business_requirements: 'Business requirements', user_flows: 'User flows', edge_cases: 'Edge cases',
  engineering_questions: 'Engineering questions', security_review: 'Security review', analytics_instrumentation: 'Analytics instrumentation',
};
function scoreCls(s: number | null): string {
  if (s == null) return 'bg-muted-foreground/40';
  if (s >= 80) return 'bg-emerald-500'; if (s >= 60) return 'bg-amber-500'; return 'bg-red-500';
}

/** Spec readiness (atlas #614): objective signals (AC coverage / assumptions / open changes) always,
 *  plus an on-demand LLM dimension assessment. "Is this specified enough for a coding agent to start?" */
function ReadinessPanel({ slug, docId }: { slug: string; docId: string }) {
  const [r, setR] = useState<Readiness | null>(null);
  const [assessing, setAssessing] = useState(false);
  const [atRisk, setAtRisk] = useState<{ requirement_ref?: string; assumption_ref?: string; assumption_status?: string }[]>([]);
  const [blocked, setBlocked] = useState<{ requirement_ref?: string; question_ref?: string; question?: string }[]>([]);
  const [depCount, setDepCount] = useState(0);
  const [inferring, setInferring] = useState(false);

  const load = useCallback(async () => {
    if (!slug || !docId) return;
    try { setR(await apiFetch<Readiness>(`/workspaces/${slug}/documents/${docId}/readiness`)); } catch { /* ignore */ }
    try {
      const d = await apiFetch<{ dependencies: unknown[]; at_risk_requirements: typeof atRisk; blocked_requirements: typeof blocked }>(`/workspaces/${slug}/documents/${docId}/dependencies`);
      setDepCount(d.dependencies?.length || 0); setAtRisk(d.at_risk_requirements || []); setBlocked(d.blocked_requirements || []);
    } catch { /* ignore */ }
  }, [slug, docId]);
  useEffect(() => { load(); }, [load]);

  const assess = async () => {
    setAssessing(true);
    try { setR(await apiFetch<Readiness>(`/workspaces/${slug}/documents/${docId}/readiness/assess`, { method: 'POST', body: '{}' })); }
    catch { /* ignore */ } finally { setAssessing(false); }
  };
  const infer = async () => {
    setInferring(true);
    try { await apiFetch(`/workspaces/${slug}/documents/${docId}/dependencies/infer`, { method: 'POST', body: '{}' }); await load(); }
    catch { /* ignore */ } finally { setInferring(false); }
  };

  if (!r) return null;
  const o = r.objective;
  const dims = r.assessment?.dimensions || {};
  const chip = 'rounded px-2 py-0.5';
  return (
    <div className="space-y-2 rounded-md border p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Readiness</h3>
        <Button size="sm" variant="outline" onClick={assess} disabled={assessing}>
          {assessing && <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />}{Object.keys(dims).length ? 'Re-assess' : 'Assess'}
        </Button>
      </div>
      <div className="flex flex-wrap gap-2 text-xs">
        <span className={`${chip} bg-muted`}>AC coverage {o.ac.pct ?? '—'}{o.ac.pct != null ? '%' : ''} ({o.ac.met}/{o.ac.total})</span>
        <span className={`${chip} bg-muted`}>Assumptions {o.assumptions.total}</span>
        {o.assumptions.unvalidated > 0 && <span className={`${chip} bg-muted text-muted-foreground`}>{o.assumptions.unvalidated} unvalidated</span>}
        {o.assumptions.at_risk > 0 && <span className={`${chip} bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200`}>{o.assumptions.at_risk} at risk</span>}
        {o.assumptions.invalidated > 0 && <span className={`${chip} bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-200`}>{o.assumptions.invalidated} invalidated</span>}
        {o.open_questions && o.open_questions.total > 0 && <span className={`${chip} bg-muted`}>Open questions {o.open_questions.total}</span>}
        {o.open_questions && o.open_questions.needs_decision > 0 && <span className={`${chip} bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200`}>{o.open_questions.needs_decision} needs decision</span>}
        {o.open_questions && o.open_questions.unknown > 0 && <span className={`${chip} bg-muted text-muted-foreground`}>{o.open_questions.unknown} unknown</span>}
        {o.open_changes > 0 && <span className={`${chip} bg-muted`}>{o.open_changes} open change{o.open_changes === 1 ? '' : 's'}</span>}
      </div>
      {r.assessment?.summary && <p className="text-xs text-muted-foreground">{r.assessment.summary}</p>}
      {Object.keys(dims).length > 0 && (
        <div className="space-y-1 pt-1">
          {Object.entries(DIM_LABEL).filter(([k]) => dims[k]).map(([k, label]) => {
            const d = dims[k];
            return (
              <div key={k} className="flex items-center gap-2 text-xs" title={d.note}>
                <span className="w-40 shrink-0 truncate text-muted-foreground">{label}</span>
                <div className="h-1.5 flex-1 rounded bg-muted">
                  <div className={`h-1.5 rounded ${scoreCls(d.score)}`} style={{ width: `${d.score ?? 0}%` }} />
                </div>
                <span className="w-8 shrink-0 text-right tabular-nums">{d.score ?? '—'}</span>
              </div>
            );
          })}
        </div>
      )}
      <div className="flex items-center justify-between border-t pt-2">
        <span className="text-xs text-muted-foreground">
          Dependencies: {depCount}{atRisk.length > 0 ? ` · ${atRisk.length} at risk` : ''}{blocked.length > 0 ? ` · ${blocked.length} blocked` : ''}
        </span>
        <Button size="sm" variant="ghost" className="h-6 text-xs" onClick={infer} disabled={inferring}>
          {inferring && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}{depCount ? 'Re-infer' : 'Infer dependencies'}
        </Button>
      </div>
      {atRisk.length > 0 && (
        <ul className="space-y-0.5">
          {atRisk.map((x, i) => (
            <li key={i} className="text-xs">
              <span className="font-medium">{x.requirement_ref}</span> rests on <span className="font-medium">{x.assumption_ref}</span>{' '}
              <span className="text-amber-700 dark:text-amber-300">({x.assumption_status})</span>
            </li>
          ))}
        </ul>
      )}
      {blocked.length > 0 && (
        <ul className="space-y-0.5">
          {blocked.map((x, i) => (
            <li key={i} className="text-xs" title={x.question}>
              <span className="font-medium">{x.requirement_ref}</span> blocked by <span className="font-medium">{x.question_ref}</span>{' '}
              <span className="text-amber-700 dark:text-amber-300">(open question)</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface Asm { id: string; ref?: string | null; statement: string; status: string; note?: string | null }

const ASM_STATUS: Record<string, { label: string; cls: string }> = {
  unvalidated: { label: 'unvalidated', cls: 'bg-muted text-muted-foreground' },
  validated: { label: 'validated', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200' },
  at_risk: { label: 'at risk', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200' },
  invalidated: { label: 'invalidated', cls: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-200' },
};
const ASM_CYCLE = ['unvalidated', 'validated', 'at_risk', 'invalidated'];

/** Assumptions on the active spec — make the load-bearing ones explicit + track validation (atlas #611).
 *  Impact Analysis can flag these "at risk" when a change threatens them. */
function AssumptionsPanel({ slug, docId }: { slug: string; docId: string }) {
  const [rows, setRows] = useState<Asm[]>([]);
  const [adding, setAdding] = useState(false);
  const [stmt, setStmt] = useState('');
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!slug || !docId) return;
    try {
      const r = await apiFetch<{ assumptions: Asm[] }>(`/workspaces/${slug}/documents/${docId}/assumptions`);
      setRows(r.assumptions ?? []);
    } catch { /* ignore */ }
  }, [slug, docId]);
  useEffect(() => { load(); }, [load]);

  const add = async () => {
    if (!stmt.trim()) return;
    setBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/assumptions`, { method: 'POST', body: JSON.stringify({ statement: stmt }) });
      setStmt(''); setAdding(false); await load();
    } catch { /* ignore */ } finally { setBusy(false); }
  };
  const cycle = async (a: Asm) => {
    const next = ASM_CYCLE[(ASM_CYCLE.indexOf(a.status) + 1) % ASM_CYCLE.length];
    try { await apiFetch(`/assumptions/${a.id}`, { method: 'PATCH', body: JSON.stringify({ status: next }) }); await load(); }
    catch { /* ignore */ }
  };

  return (
    <div className="space-y-2 rounded-md border p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Assumptions</h3>
        {!adding && <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => setAdding(true)}>+ Add</button>}
      </div>
      {adding && (
        <div className="flex gap-2">
          <input value={stmt} onChange={(e) => setStmt(e.target.value)} placeholder="We assume…"
            className="flex-1 rounded-md border bg-background px-2 py-1 text-sm" />
          <Button size="sm" onClick={add} disabled={busy}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}</Button>
          <button className="text-xs text-muted-foreground" onClick={() => setAdding(false)}>Cancel</button>
        </div>
      )}
      {rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">No assumptions yet. Make the load-bearing ones explicit so a change can flag them at risk.</p>
      ) : (
        <ul className="space-y-1">
          {rows.map((a) => (
            <li key={a.id} className="flex items-center gap-2 text-sm">
              {a.ref && <span className="rounded bg-muted px-1 py-0.5 text-[10px] font-medium text-muted-foreground">{a.ref}</span>}
              <span className="truncate">{a.statement}</span>
              <button onClick={() => cycle(a)} title="Click to change validation status"
                className={`ml-auto shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${ASM_STATUS[a.status]?.cls || ASM_STATUS.unvalidated.cls}`}>
                {ASM_STATUS[a.status]?.label || a.status}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

interface OpenQ { id: string; ref?: string | null; question: string; answer?: string | null; status: string; source?: string | null; classification: string }

const Q_CLASS: Record<string, { label: string; cls: string }> = {
  known: { label: 'known', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200' },
  inferred: { label: 'inferred', cls: 'bg-sky-100 text-sky-800 dark:bg-sky-950/50 dark:text-sky-200' },
  unknown: { label: 'unknown', cls: 'bg-muted text-muted-foreground' },
  needs_decision: { label: 'needs decision', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200' },
};
const Q_CYCLE = ['unknown', 'needs_decision', 'inferred', 'known'];

/** Open questions on the active spec, classified by the §15 taxonomy (atlas #612): known / inferred /
 *  unknown / needs-decision. Makes the spec's known-unknowns first-class + trackable; unknowns and
 *  undecided forks feed Readiness (needs-decision is a blocker). "Classify" LLM-triages open ones.
 *  variant='conversation' renders it inline in the chat (open-only, hidden when nothing needs an
 *  answer) so questions surface where the PM is working — not only in the right-pane tab. */
export function OpenQuestionsPanel({ slug, docId, variant = 'panel' }: { slug: string; docId: string; variant?: 'panel' | 'conversation' }) {
  const [rows, setRows] = useState<OpenQ[]>([]);
  const [adding, setAdding] = useState(false);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const [classifying, setClassifying] = useState(false);
  const [answeringId, setAnsweringId] = useState<string | null>(null);
  const [answerText, setAnswerText] = useState('');

  const base = `/workspaces/${slug}/documents/${docId}/open-questions`;
  const load = useCallback(async () => {
    if (!slug || !docId) return;
    try {
      const r = await apiFetch<{ open_questions: OpenQ[] }>(base);
      setRows(r.open_questions ?? []);
    } catch { /* ignore */ }
  }, [slug, docId]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, [load]);

  const add = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try { await apiFetch(base, { method: 'POST', body: JSON.stringify({ question: text }) }); setText(''); setAdding(false); await load(); }
    catch { /* ignore */ } finally { setBusy(false); }
  };
  const classifyAll = async () => {
    setClassifying(true);
    try { const r = await apiFetch<{ open_questions: OpenQ[] }>(`${base}/classify`, { method: 'POST', body: '{}' }); setRows(r.open_questions ?? []); }
    catch { /* ignore */ } finally { setClassifying(false); }
  };
  const cycle = async (q: OpenQ) => {
    const next = Q_CYCLE[(Q_CYCLE.indexOf(q.classification) + 1) % Q_CYCLE.length];
    try { await apiFetch(`${base}/${q.id}`, { method: 'POST', body: JSON.stringify({ classification: next }) }); await load(); }
    catch { /* ignore */ }
  };
  const answer = async (q: OpenQ) => {
    try { await apiFetch(`${base}/${q.id}`, { method: 'POST', body: JSON.stringify({ answer: answerText }) }); setAnsweringId(null); setAnswerText(''); await load(); }
    catch { /* ignore */ }
  };
  const dismiss = async (q: OpenQ) => {
    try { await apiFetch(`${base}/${q.id}`, { method: 'POST', body: JSON.stringify({ status: q.status === 'dismissed' ? 'open' : 'dismissed' }) }); await load(); }
    catch { /* ignore */ }
  };

  const conv = variant === 'conversation';
  // Conversation card is answer-focused (OPEN only) and stays out of the chat when there's nothing to
  // resolve. The right-pane panel shows open + answered (struck through) so it's a full ledger.
  const visible = conv ? rows.filter((q) => q.status === 'open') : rows.filter((q) => q.status !== 'dismissed');
  const hasOpen = rows.some((q) => q.status === 'open');
  if (conv && visible.length === 0) return null;

  const classifyBtn = hasOpen ? (
    <button className="text-xs text-muted-foreground hover:text-foreground disabled:opacity-50" onClick={classifyAll} disabled={classifying}>
      {classifying ? <Loader2 className="inline h-3 w-3 animate-spin" /> : 'Classify'}
    </button>
  ) : null;

  const rowsList = (
    <ul className="space-y-1.5">
      {visible.map((q) => (
        <li key={q.id} className="space-y-1 text-sm">
          <div className="flex items-center gap-2">
            {q.ref && <span className="shrink-0 rounded bg-muted px-1 py-0.5 text-[10px] font-medium text-muted-foreground">{q.ref}</span>}
            <span className={`truncate ${q.status === 'answered' ? 'text-muted-foreground line-through' : ''}`}>{q.question}</span>
            <button onClick={() => cycle(q)} title="Click to change classification"
              className={`ml-auto shrink-0 rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${Q_CLASS[q.classification]?.cls || Q_CLASS.unknown.cls}`}>
              {Q_CLASS[q.classification]?.label || q.classification}
            </button>
          </div>
          {q.status === 'answered' && q.answer ? (
            <p className="pl-2 text-xs text-muted-foreground">↳ {q.answer}</p>
          ) : answeringId === q.id ? (
            <div className="flex gap-2">
              <input value={answerText} onChange={(e) => setAnswerText(e.target.value)} placeholder="Answer…" autoFocus
                className="flex-1 rounded-md border bg-background px-2 py-1 text-xs" />
              <button className="text-xs text-foreground hover:underline" onClick={() => answer(q)}>Save</button>
              <button className="text-xs text-muted-foreground" onClick={() => { setAnsweringId(null); setAnswerText(''); }}>Cancel</button>
            </div>
          ) : (
            <div className="flex items-center gap-3 pl-2">
              <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => { setAnsweringId(q.id); setAnswerText(''); }}>Answer</button>
              <button className="text-[11px] text-muted-foreground hover:text-foreground" onClick={() => dismiss(q)}>Dismiss</button>
            </div>
          )}
        </li>
      ))}
    </ul>
  );

  if (conv) {
    return (
      <Card>
        <CardHeader className="pb-3">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <HelpCircle className="h-4 w-4 text-amber-500" /> Open questions
            <span className="text-xs font-normal text-muted-foreground">{visible.length} to resolve</span>
            <span className="ml-auto">{classifyBtn}</span>
          </CardTitle>
        </CardHeader>
        <CardContent>{rowsList}</CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-2 rounded-md border p-3">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Open questions</h3>
        <div className="flex items-center gap-2">
          {classifyBtn}
          {!adding && <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => setAdding(true)}>+ Add</button>}
        </div>
      </div>
      {adding && (
        <div className="flex gap-2">
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="What's unresolved or needs a decision?"
            className="flex-1 rounded-md border bg-background px-2 py-1 text-sm" />
          <Button size="sm" onClick={add} disabled={busy}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}</Button>
          <button className="text-xs text-muted-foreground" onClick={() => setAdding(false)}>Cancel</button>
        </div>
      )}
      {visible.length === 0 ? (
        <p className="text-xs text-muted-foreground">No open questions. Raise the unknowns + forks so they&apos;re tracked, not lost in chat.</p>
      ) : rowsList}
    </div>
  );
}

export function BuilderChanges({ slug, docId }: { slug: string; docId: string }) {
  const [changes, setChanges] = useState<Change[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState('');
  const [source, setSource] = useState('');
  const [material, setMaterial] = useState('');
  const [sourceDoc, setSourceDoc] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [reanalyzing, setReanalyzing] = useState<string | null>(null);
  const [actionId, setActionId] = useState<string | null>(null);   // per-change action in flight
  const [docs, setDocs] = useState<{ id: string; title: string }[]>([]);
  const [reviewChange, setReviewChange] = useState<Change | null>(null);   // diff-review dialog

  const load = useCallback(async () => {
    if (!slug || !docId) return;
    setLoading(true);
    try {
      const r = await apiFetch<{ change_events: Change[] }>(`/workspaces/${slug}/documents/${docId}/change-events`);
      setChanges(r.change_events ?? []);
    } catch { setChanges([]); } finally { setLoading(false); }
  }, [slug, docId]);
  useEffect(() => { load(); }, [load]);

  // Workspace docs for the optional "source/evidence" picker (atlas #609).
  useEffect(() => {
    if (!slug) { setDocs([]); return; }
    let cancelled = false;
    apiFetch<{ documents?: { id: string; title: string }[] }>(`/workspaces/${slug}/documents`)
      .then((r) => { if (!cancelled) setDocs(Array.isArray(r?.documents) ? r.documents : []); })
      .catch(() => { if (!cancelled) setDocs([]); });
    return () => { cancelled = true; };
  }, [slug]);

  const submit = async () => {
    if (!material.trim()) { setError('Paste the change signal (what happened)'); return; }
    setBusy(true); setError(null);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/change-events`, {
        method: 'POST',
        body: JSON.stringify({
          title: title || undefined, source: source || undefined,
          source_material: material, source_document_id: sourceDoc || undefined,
        }),
      });
      setTitle(''); setSource(''); setMaterial(''); setSourceDoc(''); setAdding(false);
      await load();
    } catch (e: any) {
      setError(e?.message || 'Failed to capture the change');
    } finally { setBusy(false); }
  };

  const reanalyze = async (id: string) => {
    setReanalyzing(id);
    try { await apiFetch(`/change-events/${id}/analyze`, { method: 'POST', body: '{}' }); await load(); }
    catch { /* ignore */ } finally { setReanalyzing(null); }
  };

  // propose | apply | dismiss (atlas #609) — apply/dismiss reload so the spec/decision reflect it.
  const act = async (id: string, path: 'propose' | 'apply' | 'dismiss') => {
    setActionId(id);
    try { await apiFetch(`/change-events/${id}/${path}`, { method: 'POST', body: '{}' }); await load(); }
    catch { /* ignore */ } finally { setActionId(null); }
  };

  return (
    <div className="space-y-3">
      <ReadinessPanel slug={slug} docId={docId} />
      <AssumptionsPanel slug={slug} docId={docId} />
      <OpenQuestionsPanel slug={slug} docId={docId} />
      <div className="flex items-center justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold"><Zap className="h-4 w-4" /> Change events</h2>
          <p className="text-xs text-muted-foreground">Capture what changed; see which requirements it affects — no PRD reread.</p>
        </div>
        {!adding && (
          <Button size="sm" onClick={() => { setAdding(true); setError(null); }}>
            <Plus className="mr-1 h-4 w-4" /> Add change
          </Button>
        )}
      </div>

      {adding && (
        <div className="space-y-2 rounded-md border p-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">New change</span>
            <button onClick={() => setAdding(false)} aria-label="Cancel"><X className="h-4 w-4 text-muted-foreground" /></button>
          </div>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title (optional)"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="Source (e.g. Stripe announcement, Slack #eng)"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          {docs.length > 0 && (
            <select value={sourceDoc} onChange={(e) => setSourceDoc(e.target.value)}
              className="w-full rounded-md border bg-background px-2 py-1.5 text-sm">
              <option value="">Attach a source / evidence doc (optional)</option>
              {docs.filter((d) => d.id !== docId).map((d) => (
                <option key={d.id} value={d.id}>{d.title || 'Untitled'}</option>
              ))}
            </select>
          )}
          <textarea value={material} onChange={(e) => setMaterial(e.target.value)} rows={4}
            placeholder="Paste what happened — the customer request, API change, engineering constraint, competitor move…"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          {error && <p className="text-sm text-destructive">{error}</p>}
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={submit} disabled={busy}>
              {busy ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Zap className="mr-1 h-4 w-4" />}
              Capture + analyze impact
            </Button>
            <span className="text-xs text-muted-foreground">Analysis runs on save (a few seconds).</span>
          </div>
        </div>
      )}

      {loading ? (
        <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
      ) : changes.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No change events yet. Capture the first signal that could affect this spec.</p>
      ) : (
        <div className="space-y-3">
          {changes.map((c) => (
            <div key={c.id} className="rounded-md border p-3">
              <div className="flex items-center gap-2">
                {c.ref && <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">{c.ref}</span>}
                <span className="truncate text-sm font-medium">{c.title || 'Change'}</span>
                {c.source && <span className="truncate text-xs text-muted-foreground">· {c.source}</span>}
                <button onClick={() => reanalyze(c.id)} className="ml-auto text-xs text-muted-foreground hover:text-foreground" title="Re-run impact">
                  {reanalyzing === c.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Re-analyze'}
                </button>
              </div>
              {c.impact?.summary && <p className="mt-1 text-sm">{c.impact.summary}</p>}
              {c.impact?.affected && c.impact.affected.length > 0 ? (
                <ul className="mt-2 space-y-1">
                  {c.impact.affected.map((a, i) => (
                    <li key={i} className="flex items-start gap-2 text-sm">
                      <span className={`mt-0.5 rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${SEV_CLS[a.severity] || SEV_CLS.low}`}>{a.severity}</span>
                      <span className="font-medium">{a.target_ref || a.target_type}</span>
                      <span className="text-muted-foreground">— {a.rationale}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-xs text-muted-foreground">
                  {c.status === 'analyzed' ? 'No spec objects affected.' : 'Not analyzed yet.'}
                </p>
              )}

              {/* Change → proposal → decision loop (atlas #609) */}
              <div className="mt-2 border-t pt-2">
                {c.status === 'applied' ? (
                  <p className="text-xs text-emerald-700 dark:text-emerald-300">✓ Applied to the spec — decision recorded.</p>
                ) : c.status === 'dismissed' ? (
                  <p className="text-xs text-muted-foreground">Dismissed — no spec change.</p>
                ) : (c.proposal?.edits?.length || c.proposal?.revised_body || c.proposal?.addendum) ? (
                  <div className="space-y-2">
                    {c.proposal.summary && (
                      <p className="text-sm">
                        <span className="font-medium">Proposed:</span> {c.proposal.summary}
                        {c.proposal.source === 'command_override' && c.proposal.command && (
                          <span className="ml-1.5 text-xs text-muted-foreground">· via {c.proposal.command} (external)</span>
                        )}
                      </p>
                    )}
                    <div className="flex items-center gap-2">
                      <Button size="sm" onClick={() => setReviewChange(c)}>
                        Review {c.proposal.edits?.length ? `${c.proposal.edits.length} edit${c.proposal.edits.length === 1 ? '' : 's'}` : 'proposal'}
                      </Button>
                      <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => act(c.id, 'dismiss')}>Dismiss</button>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-center gap-2">
                    <Button size="sm" variant="outline" onClick={() => act(c.id, 'propose')} disabled={actionId === c.id}>
                      {actionId === c.id && <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" />}Propose revision
                    </Button>
                    <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => act(c.id, 'dismiss')}>Dismiss</button>
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Diff review dialog (atlas #617): old→new per section; apply splices in place. */}
      <Dialog open={!!reviewChange} onOpenChange={(o) => { if (!o) setReviewChange(null); }}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>Review changes{reviewChange?.ref ? ` · ${reviewChange.ref}` : ''}</DialogTitle>
          </DialogHeader>
          {reviewChange?.proposal?.summary && (
            <p className="text-sm text-muted-foreground">{reviewChange.proposal.summary}</p>
          )}
          <div className="max-h-[60vh] space-y-4 overflow-auto">
            {reviewChange?.proposal?.edits?.length ? (
              reviewChange.proposal.edits.map((e, i) => (
                <div key={i} className="space-y-1">
                  <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{e.section_title}</p>
                  <DiffBlock oldText={e.old_content} newText={e.new_content} />
                </div>
              ))
            ) : reviewChange?.proposal?.revised_body ? (
              <pre className="whitespace-pre-wrap rounded bg-muted p-2 text-xs">{reviewChange.proposal.revised_body}</pre>
            ) : reviewChange?.proposal?.addendum ? (
              <pre className="whitespace-pre-wrap rounded bg-muted p-2 text-xs">{reviewChange.proposal.addendum}</pre>
            ) : (
              <p className="text-sm text-muted-foreground">Nothing to show.</p>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              onClick={async () => { const id = reviewChange?.id; if (id) { await act(id, 'apply'); setReviewChange(null); } }}
              disabled={!!reviewChange && actionId === reviewChange.id}>
              {!!reviewChange && actionId === reviewChange.id && <Loader2 className="mr-1 h-4 w-4 animate-spin" />}Apply to spec
            </Button>
            <Button variant="outline"
              onClick={async () => { const id = reviewChange?.id; if (id) { await act(id, 'dismiss'); setReviewChange(null); } }}>
              Dismiss
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}


/**
 * BuilderChangesDigest (atlas #610) — the workspace-wide "what changed" digest, shown in the Changes
 * tab when no single spec is selected. Recent change events across ALL the workspace's specs; click
 * one to open its spec and review/apply.
 */
export function BuilderChangesDigest({ slug, onOpenSpec }: { slug: string; onOpenSpec: (docId: string) => void }) {
  const [rows, setRows] = useState<Change[]>([]);
  const [loading, setLoading] = useState(true);
  const [ingOpen, setIngOpen] = useState(false);
  const [ingSource, setIngSource] = useState('');
  const [ingMaterial, setIngMaterial] = useState('');
  const [ingesting, setIngesting] = useState(false);
  const [ingResult, setIngResult] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!slug) { setRows([]); setLoading(false); return; }
    setLoading(true);
    try {
      const r = await apiFetch<{ change_events: Change[] }>(`/workspaces/${slug}/change-events`);
      setRows(r.change_events ?? []);
    } catch { setRows([]); } finally { setLoading(false); }
  }, [slug]);
  useEffect(() => { load(); }, [load]);

  const ingest = async () => {
    if (!ingMaterial.trim()) { setIngResult('Paste a signal first'); return; }
    setIngesting(true); setIngResult(null);
    try {
      const r = await apiFetch<{ matched: boolean; document_title?: string }>(`/workspaces/${slug}/ingest-signal`, {
        method: 'POST', body: JSON.stringify({ source: ingSource || undefined, source_material: ingMaterial }),
      });
      if (r.matched) {
        setIngResult(`Routed → ${r.document_title || 'a spec'}`);
        setIngSource(''); setIngMaterial(''); setIngOpen(false); await load();
      } else {
        setIngResult('No spec clearly matched this signal.');
      }
    } catch (e: any) { setIngResult(e?.message || 'Ingest failed'); }
    finally { setIngesting(false); }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold"><Zap className="h-4 w-4" /> What changed</h2>
          <p className="text-xs text-muted-foreground">Recent signals across all your specs. Open one to review or apply.</p>
        </div>
        {!ingOpen && (
          <Button size="sm" variant="outline" onClick={() => { setIngOpen(true); setIngResult(null); }}>
            <Plus className="mr-1 h-4 w-4" /> Ingest a signal
          </Button>
        )}
      </div>

      {ingOpen && (
        <div className="space-y-2 rounded-md border p-3">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium">Ingest a signal</span>
            <button onClick={() => setIngOpen(false)} aria-label="Cancel"><X className="h-4 w-4 text-muted-foreground" /></button>
          </div>
          <p className="text-xs text-muted-foreground">Atlas routes it to the spec it most likely affects, then analyzes impact — the same endpoint a Slack/Linear/Jira automation would call.</p>
          <input value={ingSource} onChange={(e) => setIngSource(e.target.value)} placeholder="Source (e.g. Slack #eng, Linear, Stripe)"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          <textarea value={ingMaterial} onChange={(e) => setIngMaterial(e.target.value)} rows={3}
            placeholder="Paste the signal — what happened out in the world…"
            className="w-full rounded-md border bg-background px-2 py-1.5 text-sm" />
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={ingest} disabled={ingesting}>
              {ingesting ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Zap className="mr-1 h-4 w-4" />}Route + analyze
            </Button>
            {ingResult && <span className="text-xs text-muted-foreground">{ingResult}</span>}
          </div>
        </div>
      )}
      {!ingOpen && ingResult && <p className="text-xs text-muted-foreground">{ingResult}</p>}

      {loading ? (
        <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
      ) : rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No change events yet. Select a spec to capture one, or connect a source.</p>
      ) : (
        <div className="space-y-2">
          {rows.map((c) => (
            <button key={c.id} onClick={() => c.document_id && onOpenSpec(c.document_id)}
              className="block w-full rounded-md border p-3 text-left hover:bg-accent">
              <div className="flex items-center gap-2">
                {c.ref && <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium text-muted-foreground">{c.ref}</span>}
                <span className="truncate text-sm font-medium">{c.title || 'Change'}</span>
                <span className="ml-auto shrink-0 text-[10px] uppercase text-muted-foreground">{STATUS_LABEL[c.status] || c.status}</span>
              </div>
              <p className="truncate text-xs text-muted-foreground">
                in {c.document_title || 'spec'}{c.impact?.summary ? ` · ${c.impact.summary}` : ''}
              </p>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
