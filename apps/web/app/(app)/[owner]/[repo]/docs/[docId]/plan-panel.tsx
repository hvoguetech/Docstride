'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { subscribeRunStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, Sparkles, HelpCircle, Lock, Check, AlertTriangle } from 'lucide-react';
import { issueHref } from '@/lib/issue-key';

// Spec Planner (SDLC refiner) — decompose a spec into an epic + INVEST user stories with BDD
// acceptance criteria. propose→review→create, human-gated. The proposal is produced by a STREAMED
// run (POST /plan/stream → SpecPlannerEngine via the RunEngine port). Two things make it durable
// (atlas #463): (1) the run is RESTORED on open (GET /plan/latest → hydrate off its timeline) so a
// closed dialog / re-opened tab doesn't lose it and doesn't re-lock the spec with a fresh run; and
// (2) clarifying questions are the PERSISTED SpecQuestion rows (GET/POST /questions), so answering
// is recorded — answered ones drop off and the engine folds them into the next re-plan (it falls
// back to stored answers when none are passed). Nothing is created until Create.
//
// This is the CHROME-LESS panel: no Dialog/header. PlanDialog wraps it as a modal (doc page); the
// Builder Plan tab embeds it inline (atlas #458). The container supplies its own heading.

type AC = { given?: string; when?: string; then?: string; text?: string };
type Story = {
  title: string; as_a: string; i_want: string; so_that: string;
  priority: string; invest_notes: string; acceptance_criteria: AC[];
};
type Plan = {
  enabled: boolean; reason?: string;
  epic: { title: string; summary: string };
  stories: Story[];
  clarifying_questions: (string | { question: string; options?: string[]; multi?: boolean })[];
};
export type PlanCreateResult = {
  epic: { number: number } | null; issues: { number: number }[]; created: number;
};
interface Question {
  id: string; question: string; answer: string | null; status: string;
  source: string; options: string[]; multi: boolean; answered_at: string | null;
}

const acText = (ac: AC) => ac.text || `Given ${ac.given} · When ${ac.when} · Then ${ac.then}`;
const isTerminal = (s: string) => s === 'completed' || s === 'failed' || s === 'aborted';

export function PlanPanel({
  owner, repo, docId, active = true, onLocked, onCreated, onExit, onCancel,
}: {
  owner: string; repo: string; docId: string;
  // When this flips true the panel RESTORES the last planner run (or launches one if none exists);
  // false tears the stream down.
  active?: boolean;
  onLocked?: () => void;
  onCreated?: (result: PlanCreateResult) => void;
  onExit?: () => void;    // dismiss after a successful create (modal: close; Builder: collapse)
  onCancel?: () => void;  // optional explicit cancel affordance (renders a Cancel button)
}) {
  const router = useRouter();
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [thinking, setThinking] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [include, setInclude] = useState<Record<number, boolean>>({});
  const [makeEpic, setMakeEpic] = useState(true);
  // Revision the plan is pinned to (null until a run opens). Running the planner hard-locks the
  // spec to this revision; editing requires unlocking, and re-planning re-pins + re-locks.
  const [pinnedRev, setPinnedRev] = useState<number | null>(null);
  // Persisted clarifying questions (SpecQuestion rows) — answering these is RECORDED server-side.
  const [questions, setQuestions] = useState<Question[]>([]);
  const [savingId, setSavingId] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const thinkRef = useRef('');
  const rafRef = useRef<number | null>(null);
  const gotPlanRef = useRef(false);

  const flushThinking = () => {
    if (rafRef.current != null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setThinking(thinkRef.current);
    });
  };

  const applyPlan = (p: Plan) => {
    gotPlanRef.current = true;
    setPlan(p);
    setInclude(Object.fromEntries((p.stories || []).map((_, i) => [i, true])));
    setMakeEpic(!!p.epic?.title);
  };

  const loadQuestions = async () => {
    try {
      const res = await apiFetch<{ questions: Question[] }>(`${base}/questions`);
      setQuestions(res.questions || []);
    } catch { /* non-fatal — the plan still shows */ }
  };

  // Pull the normalized plan (and reasoning) off the run's persisted timeline — works whether or
  // not the live stream delivered, and is how a completed run is RESTORED. Returns run status.
  const consolidatePlan = async (runId: string): Promise<string> => {
    let status = '';
    try {
      const run = await apiFetch<{ status: string }>(`/runs/${runId}`);
      status = (run.status || '').toLowerCase();
    } catch { /* keep polling */ }
    if (!gotPlanRef.current) {
      try {
        const res = await apiFetch<{ events: Array<{ type: string; role?: string | null; preview?: string | null; payload?: unknown }> }>(
          `/runs/${runId}/events`,
        );
        const rows = res.events || [];
        if (!thinkRef.current) {
          const think = rows.filter((e) => e.type === 'thinking').map((e) => e.preview || '').join('\n').trim();
          if (think) { thinkRef.current = think; setThinking(think); }
        }
        const row = [...rows].reverse().find((e) => e.type === 'message' && e.role === 'assistant' && !!e.payload);
        if (row?.payload) applyPlan(row.payload as Plan);
      } catch { /* poll will retry */ }
    }
    return status;
  };

  // Watch a run (live stream + durable poll) until it yields the plan or reaches a terminal state.
  // Used both for a freshly-launched run and to re-attach to an in-flight one on restore.
  const watch = async (runId: string, ac: AbortController) => {
    setStreaming(true);
    const live = subscribeRunStream(runId, {
      signal: ac.signal,
      onFrame: (f) => {
        if (f.type === 'thinking_delta') { thinkRef.current += f.text ?? ''; flushThinking(); return; }
        if (f.type === 'message' && f.role === 'assistant' && f.payload) { applyPlan(f.payload as Plan); return; }
        if (f.type === 'run_completed' || f.type === 'reconciled') { ac.abort(); return; }
      },
    }).catch((e: any) => { if (e?.name !== 'AbortError') { /* the poll surfaces the plan */ } });

    const poll = (async () => {
      const t0 = Date.now();
      const DEADLINE_MS = 180_000;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (ac.signal.aborted) return;
        const status = await consolidatePlan(runId);
        if (gotPlanRef.current || isTerminal(status)) { ac.abort(); return; }
        if (Date.now() - t0 > DEADLINE_MS) { ac.abort(); return; }
      }
    })();

    try {
      await Promise.race([live, poll]);
      await consolidatePlan(runId); // final pass (covers the live run_completed path)
    } finally {
      ac.abort();
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setThinking(thinkRef.current);
      setStreaming(false);
      if (!gotPlanRef.current) {
        setError('The planner did not return a usable plan — the run may still be pending (is the worker running?).');
      }
      await loadQuestions();
    }
  };

  // Launch a FRESH planner run (locks + re-pins the spec). ``answers`` is optional — the engine
  // also folds in the recorded SpecQuestion answers, so re-planning after answering needs nothing.
  const generate = async (answers: { question: string; answer: string }[] = []) => {
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setError(null); setPlan(null); setThinking(''); thinkRef.current = '';
    gotPlanRef.current = false; setInclude({}); setMakeEpic(true); setPinnedRev(null);

    let runId = '';
    try {
      const launch = await apiFetch<{ run_id: string; revision_number: number | null; locked: boolean }>(
        `${base}/plan/stream`, { method: 'POST', body: JSON.stringify({ answers }) },
      );
      runId = launch.run_id;
      setPinnedRev(launch.revision_number ?? null);
      if (launch.locked) onLocked?.();
    } catch (e: any) {
      setStreaming(false);
      setError(e?.message || 'Failed to start the planner');
      return;
    }
    await watch(runId, ac);
  };

  // Restore the last planner run instead of re-running (atlas #463): a completed run hydrates from
  // its timeline; an in-flight one re-attaches to its stream; if the planner never ran here, launch.
  const restore = async () => {
    abortRef.current?.abort();
    setError(null); setPlan(null); setThinking(''); thinkRef.current = ''; gotPlanRef.current = false;
    loadQuestions();
    let latest: { run_id: string | null; status: string | null; revision_number: number | null; locked: boolean };
    try {
      latest = await apiFetch(`${base}/plan/latest`);
    } catch {
      return generate();
    }
    if (!latest.run_id) return generate();  // never planned here → run now
    setPinnedRev(latest.revision_number ?? null);
    const st = (latest.status || '').toLowerCase();
    if (st && !isTerminal(st)) {
      // Re-attach to the in-flight run rather than starting a second one.
      const ac = new AbortController();
      abortRef.current = ac;
      await watch(latest.run_id, ac);
    } else {
      await consolidatePlan(latest.run_id);
      await loadQuestions();
      if (!gotPlanRef.current) {
        setError('The last plan run left no usable proposal — Re-generate to try again.');
      }
    }
  };

  // Restore/launch when the panel activates; tear the stream down when it deactivates.
  useEffect(() => {
    if (active) restore();
    else { abortRef.current?.abort(); setPlan(null); setError(null); setThinking(''); thinkRef.current = ''; }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);
  useEffect(() => () => {
    abortRef.current?.abort();
    if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
  }, []);

  const saveAnswer = async (q: Question, answer: string) => {
    setSavingId(q.id);
    try {
      const updated = await apiFetch<Question>(`${base}/questions/${q.id}/answer`, {
        method: 'POST', body: JSON.stringify({ answer }),
      });
      setQuestions((prev) => prev.map((x) => (x.id === q.id ? updated : x)));
    } catch (e: any) {
      setError(e?.message || 'Failed to save answer');
    } finally {
      setSavingId(null);
    }
  };

  const dismiss = async (q: Question) => {
    setSavingId(q.id);
    try {
      const updated = await apiFetch<Question>(`${base}/questions/${q.id}/dismiss`, { method: 'POST' });
      setQuestions((prev) => prev.map((x) => (x.id === q.id ? updated : x)));
    } catch (e: any) {
      setError(e?.message || 'Failed to update question');
    } finally {
      setSavingId(null);
    }
  };

  const create = async () => {
    if (!plan) return;
    const stories = plan.stories.filter((_, i) => include[i]);
    if (!stories.length && !(makeEpic && plan.epic.title)) { setError('Select at least one story (or the epic).'); return; }
    setCreating(true); setError(null);
    try {
      const res = await apiFetch<PlanCreateResult>(
        `${base}/plan/create`,
        { method: 'POST', body: JSON.stringify({ epic: plan.epic, create_epic: makeEpic, stories }) },
      );
      onExit?.();
      if (onCreated) { onCreated(res); return; }  // embedder stays in place + refreshes, no navigation
      const dest = res.epic?.number ?? res.issues[0]?.number;
      if (dest) router.push(issueHref(owner, repo, dest));
    } catch (e: any) { setError(e?.message || 'Failed to create issues'); }
    finally { setCreating(false); }
  };

  const answerable = questions.filter((q) => q.status !== 'dismissed');  // open + answered — all editable
  const dismissedQs = questions.filter((q) => q.status === 'dismissed');
  const answeredCount = questions.filter((q) => q.status === 'answered').length;
  const openCount = questions.filter((q) => q.status === 'open').length;

  return (
    <div className="space-y-3">
      {pinnedRev != null && (
        <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200">
          <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Spec locked and pinned to <span className="font-medium">revision {pinnedRev}</span>.
            Editing is blocked until you unlock it; re-planning re-pins to the latest revision.
          </span>
        </div>
      )}

      {(streaming || thinking) && (
        <div className="space-y-2">
          {streaming && !plan && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Planning…
            </div>
          )}
          <Reasoning text={thinking} active={streaming && !plan} />
        </div>
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
      {plan && !plan.enabled && <p className="text-sm text-muted-foreground">{plan.reason}</p>}

      {/* Clarifying questions — the PERSISTED rows, so answers are recorded and answered ones don't
          come back on the next re-plan (the engine folds recorded answers in). Flat section (no outer
          box) — each question is its own light card. */}
      {questions.length > 0 && (
        <div className="space-y-2 text-sm">
          <div className="flex items-center gap-1.5 font-medium">
            <HelpCircle className="h-4 w-4" /> Clarifying questions
            <span className="text-xs font-normal text-muted-foreground">
              {answeredCount}/{questions.length} answered{openCount > 0 && ` · ${openCount} to answer`}
            </span>
          </div>
          {/* Every question stays here (open AND answered) so you can review + change answers. */}
          {answerable.map((q) => (
            <QuestionRow
              key={q.id}
              q={q}
              saving={savingId === q.id}
              onSave={(answer) => saveAnswer(q, answer)}
              onDismiss={() => dismiss(q)}
            />
          ))}
          {dismissedQs.map((q) => (
            <div key={q.id} className="flex items-center justify-between rounded-md border border-dashed bg-background px-2 py-1.5 text-xs text-muted-foreground">
              <span className="min-w-0 flex-1 truncate line-through" title={q.question}>{q.question}</span>
              <Button size="sm" variant="ghost" className="h-6 shrink-0 text-xs" onClick={() => dismiss(q)} disabled={savingId === q.id}>
                Un-dismiss
              </Button>
            </div>
          ))}
        </div>
      )}

      {/* This plan reflects only what the spec already states — open questions were recorded, NOT
          guessed. Make that explicit and offer a one-click re-plan once some are answered. */}
      {plan && plan.enabled && openCount > 0 && (
        <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span className="flex-1">
            This plan doesn't reflect {openCount} open question{openCount > 1 ? 's' : ''} yet — it's grounded only in
            what the spec already states (open points were recorded, not guessed). Answer them above, then re-plan.
          </span>
          <Button size="sm" variant="outline" className="h-6 shrink-0 gap-1 text-xs" onClick={() => generate()}
                  disabled={streaming || creating || answeredCount === 0} title={answeredCount === 0 ? 'Answer at least one question first' : 'Re-plan folding in your answers'}>
            {streaming ? <Loader2 className="h-3 w-3 animate-spin" /> : <Sparkles className="h-3 w-3" />} Re-plan
          </Button>
        </div>
      )}

      {plan && plan.enabled && (
        <div className="space-y-4">
          {plan.epic.title && (
            <label className="flex items-start gap-2 rounded-md border p-3">
              <input type="checkbox" checked={makeEpic} onChange={(e) => setMakeEpic(e.target.checked)} className="mt-1" />
              <div className="min-w-0">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">Epic</div>
                <div className="font-medium">{plan.epic.title}</div>
                {plan.epic.summary && <div className="text-sm text-muted-foreground">{plan.epic.summary}</div>}
              </div>
            </label>
          )}

          {plan.stories.length > 0 && (
            <div className="space-y-2">
              <div className="text-[10px] uppercase tracking-wide text-muted-foreground">User stories ({plan.stories.length})</div>
              {plan.stories.map((s, i) => (
                <label key={i} className="flex items-start gap-2 rounded-md border p-3">
                  <input type="checkbox" checked={!!include[i]} onChange={(e) => setInclude((v) => ({ ...v, [i]: e.target.checked }))} className="mt-1" />
                  <div className="min-w-0">
                    <div className="font-medium">
                      {s.title}{' '}
                      <span className="rounded bg-muted px-1 text-[10px] capitalize text-muted-foreground">{s.priority}</span>
                    </div>
                    {(s.as_a || s.i_want || s.so_that) && (
                      <div className="text-sm text-muted-foreground">As a {s.as_a}, I want {s.i_want}, so that {s.so_that}.</div>
                    )}
                    {s.acceptance_criteria.length > 0 && (
                      <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">
                        {s.acceptance_criteria.map((ac, j) => <li key={j}>{acText(ac)}</li>)}
                      </ul>
                    )}
                  </div>
                </label>
              ))}
            </div>
          )}
          {plan.stories.length === 0 && openCount > 0 && (
            <p className="text-sm text-muted-foreground">
              The spec is under-specified — answer the questions above and click “Re-plan with answers”.
            </p>
          )}
        </div>
      )}

      <div className="flex justify-end gap-2 pt-1">
        {onCancel && (
          <Button variant="ghost" onClick={() => { abortRef.current?.abort(); onCancel(); }} disabled={creating}>Cancel</Button>
        )}
        <Button variant="ghost" onClick={() => generate()} disabled={streaming || creating}>Re-generate</Button>
        <Button onClick={create} disabled={!plan?.enabled || creating || streaming}>
          {creating && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />} Create issues
        </Button>
      </div>
    </div>
  );
}

const MULTI_SEP = ' | ';

// One persisted clarifying question as MCQ (Claude-Code style): clickable options + an "Other…"
// free-text escape. AUTO-SAVES — single-select on click, multi-select on each toggle, free text on
// blur — no per-question Save button. Answered questions stay editable: the saved choice is
// pre-selected and changing it re-saves; clearing it (empty) reopens the question.
function QuestionRow({
  q, saving, onSave, onDismiss,
}: {
  q: Question; saving: boolean; onSave: (answer: string) => void; onDismiss: () => void;
}) {
  const options = q.options || [];
  const hasOptions = options.length > 0;
  const answered = q.status === 'answered';
  // An answer that isn't one of the offered options (single-select) is a custom "Other" answer.
  const answerIsCustom = !!q.answer && hasOptions && !q.multi && !options.includes(q.answer);

  const [sel, setSel] = useState<string[]>(() => {
    if (!q.answer) return [];
    if (q.multi) return q.answer.split('|').map((s) => s.trim()).filter(Boolean);
    return options.includes(q.answer) ? [q.answer] : [];
  });
  const [other, setOther] = useState(!hasOptions || answerIsCustom);
  const [otherText, setOtherText] = useState(!hasOptions || answerIsCustom ? (q.answer ?? '') : '');

  const chosen = (opt: string) => sel.includes(opt);
  const pickSingle = (opt: string) => { setSel([opt]); onSave(opt); };          // auto-save
  const toggleMulti = (opt: string) => {
    const next = sel.includes(opt) ? sel.filter((x) => x !== opt) : [...sel, opt];
    setSel(next);
    onSave(next.join(MULTI_SEP));                                                // auto-save the new set
  };
  const saveOther = () => onSave(otherText.trim());                             // auto-save on blur

  return (
    <div className={cn(
      'space-y-1.5 rounded-md border px-2 py-2',
      answered ? 'border-emerald-300/60 bg-emerald-50/40 dark:border-emerald-900/40 dark:bg-emerald-950/20' : 'bg-background',
    )}>
      <div className="flex items-start gap-1.5">
        {answered
          ? <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-500" />
          : <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />}
        <span className="text-xs font-medium">
          {q.question}
          {q.multi && <span className="ml-1 text-[10px] font-normal text-muted-foreground">(select all)</span>}
        </span>
      </div>

      {hasOptions && !other && (
        <div className="flex flex-wrap gap-1.5">
          {options.map((opt) => (
            <button
              key={opt}
              type="button"
              onClick={() => (q.multi ? toggleMulti(opt) : pickSingle(opt))}
              className={cn(
                'rounded-full border px-2.5 py-1 text-xs transition-colors',
                chosen(opt) ? 'border-primary bg-primary/10 text-primary' : 'hover:bg-muted',
              )}
            >
              {q.multi && chosen(opt) && '✓ '}{opt}
            </button>
          ))}
          <button
            type="button"
            onClick={() => setOther(true)}
            className="rounded-full border px-2.5 py-1 text-xs text-muted-foreground hover:bg-muted"
          >
            Other…
          </button>
        </div>
      )}

      {other && (
        <Textarea
          value={otherText}
          onChange={(e) => setOtherText(e.target.value)}
          onBlur={saveOther}
          placeholder="Type an answer…"
          rows={2}
          className="text-xs"
        />
      )}

      <div className="flex items-center justify-between">
        <span className="text-[10px] uppercase tracking-wide text-muted-foreground/70">
          {saving ? 'saving…' : answered ? 'saved' : ''}
        </span>
        <div className="flex items-center gap-1">
          {hasOptions && other && (
            <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => setOther(false)}>
              Back to options
            </Button>
          )}
          <Button
            size="sm" variant="ghost" className="h-7 text-xs text-muted-foreground"
            onClick={onDismiss} disabled={saving} title="Not applicable — resolve without an answer"
          >
            N/A
          </Button>
        </div>
      </div>
    </div>
  );
}
