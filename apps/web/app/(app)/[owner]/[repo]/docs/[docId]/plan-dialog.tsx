'use client';

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { subscribeRunStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Loader2, Sparkles, HelpCircle, Lock } from 'lucide-react';

// Spec Planner (SDLC refiner) — decompose a spec into an epic + INVEST user stories with BDD
// acceptance criteria. propose→review→create, human-gated. The proposal is now produced by a
// STREAMED run (POST /plan/stream → SpecPlannerEngine via the RunEngine port): we watch the
// planner think live, capture its normalized plan off the run's timeline, the human reviews/
// toggles, then POST /plan/create makes the epic + issues. Nothing is created until Create.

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

const acText = (ac: AC) => ac.text || `Given ${ac.given} · When ${ac.when} · Then ${ac.then}`;

export function PlanDialog({
  owner, repo, docId, open, onOpenChange, onLocked, onCreated,
}: {
  owner: string; repo: string; docId: string; open: boolean; onOpenChange: (o: boolean) => void;
  // Called after the planner run locks the spec, so the parent can refetch the document and
  // reflect its now-locked state in the editor.
  onLocked?: () => void;
  // Called after issues are created. When provided, the dialog does NOT navigate to the new epic
  // (the default doc-page behavior) — the embedder (e.g. the Builder Plan tab) stays in place and
  // refreshes its own plan view instead.
  onCreated?: (result: { epic: { number: number } | null; issues: { number: number }[]; created: number }) => void;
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
  // Revision the plan is pinned to (null until the run opens). Running the planner hard-locks
  // the spec to this revision; editing requires unlocking, and re-planning re-pins + re-locks.
  const [pinnedRev, setPinnedRev] = useState<number | null>(null);
  // Inline answers to the planner's clarifying questions, keyed by question index. `selected` holds
  // chosen MCQ options; `other` is free-text refinement alongside options; `text` is the answer for
  // an option-less (free-text) question. Folded back into the planner via generate() on "Re-plan".
  const [qstate, setQstate] = useState<Record<number, { selected: string[]; other: string; text: string }>>({});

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

  // Pull the normalized plan (and reasoning) off the run's persisted timeline. This is what makes
  // the dialog show a result regardless of the live path — it works whenever the run executed,
  // independent of RUN_STREAM_FANOUT / the eager "connected-then-silence" race. Returns status.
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

  const generate = async (answers: { question: string; answer: string }[] = []) => {
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    setError(null); setPlan(null); setThinking(''); thinkRef.current = '';
    gotPlanRef.current = false; setInclude({}); setMakeEpic(true); setStreaming(true);
    setPinnedRev(null); setQstate({});

    let runId = '';
    try {
      const launch = await apiFetch<{ run_id: string; revision_number: number | null; locked: boolean }>(
        `${base}/plan/stream`, { method: 'POST', body: JSON.stringify({ answers }) },
      );
      runId = launch.run_id;
      setPinnedRev(launch.revision_number ?? null);
      // The run has locked the spec — let the parent refetch so the editor shows it locked.
      if (launch.locked) onLocked?.();
    } catch (e: any) {
      setStreaming(false);
      setError(e?.message || 'Failed to start the planner');
      return;
    }

    // (1) Live stream — thinking deltas + the normalized plan (assistant message frame, payload=plan).
    const live = subscribeRunStream(runId, {
      signal: ac.signal,
      onFrame: (f) => {
        if (f.type === 'thinking_delta') { thinkRef.current += f.text ?? ''; flushThinking(); return; }
        if (f.type === 'message' && f.role === 'assistant' && f.payload) { applyPlan(f.payload as Plan); return; }
        if (f.type === 'run_completed' || f.type === 'reconciled') { ac.abort(); return; }
      },
    }).catch((e: any) => { if (e?.name !== 'AbortError') { /* the poll surfaces the plan */ } });

    // (2) Durable poll — pulls the plan off the persisted timeline whether or not live delivered;
    // stops as soon as we have the plan (the deliverable) or the run reaches a terminal state.
    const poll = (async () => {
      const t0 = Date.now();
      const DEADLINE_MS = 180_000;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (ac.signal.aborted) return;
        const status = await consolidatePlan(runId);
        if (gotPlanRef.current || status === 'completed' || status === 'failed' || status === 'aborted') { ac.abort(); return; }
        if (Date.now() - t0 > DEADLINE_MS) { ac.abort(); return; }
      }
    })();

    try {
      await Promise.race([live, poll]);
      await consolidatePlan(runId); // final pass (covers the live run_completed path)
    } finally {
      ac.abort(); // stop the dangling poll
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setThinking(thinkRef.current);
      setStreaming(false);
      if (!gotPlanRef.current) {
        setError('The planner did not return a usable plan — the run may still be pending (is the worker running?).');
      }
    }
  };

  // Generate a fresh proposal each time the dialog opens; tear the stream down on close/unmount.
  useEffect(() => {
    if (open) generate();
    else { abortRef.current?.abort(); setPlan(null); setError(null); setThinking(''); thinkRef.current = ''; }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => () => {
    abortRef.current?.abort();
    if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
  }, []);

  const create = async () => {
    if (!plan) return;
    const stories = plan.stories.filter((_, i) => include[i]);
    if (!stories.length && !(makeEpic && plan.epic.title)) { setError('Select at least one story (or the epic).'); return; }
    setCreating(true); setError(null);
    try {
      const res = await apiFetch<{ epic: { number: number } | null; issues: { number: number }[]; created: number }>(
        `${base}/plan/create`,
        { method: 'POST', body: JSON.stringify({ epic: plan.epic, create_epic: makeEpic, stories }) },
      );
      onOpenChange(false);
      if (onCreated) { onCreated(res); return; }  // embedded (Builder): stay + refresh, don't navigate
      const dest = res.epic?.number ?? res.issues[0]?.number;
      if (dest) router.push(`/${owner}/${repo}/issues/${dest}`);
    } catch (e: any) { setError(e?.message || 'Failed to create issues'); }
    finally { setCreating(false); }
  };

  // Fold the inline clarifying-question answers into the planner's {question, answer} shape,
  // dropping any left blank. Called to re-plan with the human's guidance folded in.
  const collectAnswers = (): { question: string; answer: string }[] =>
    (plan?.clarifying_questions || [])
      .map((q, i) => {
        const question = typeof q === 'string' ? q : q.question;
        const hasOpts = typeof q !== 'string' && (q.options || []).length > 0;
        const st = qstate[i] || { selected: [], other: '', text: '' };
        const answer = hasOpts
          ? [...st.selected, st.other.trim()].filter(Boolean).join('; ')
          : st.text.trim();
        return { question, answer };
      })
      .filter((a) => a.answer);
  const pendingAnswers = plan ? collectAnswers() : [];

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-primary" /> Plan issues from this spec
          </DialogTitle>
          <DialogDescription>
            Watch the planner decompose the spec, then review the proposed epic + user stories
            (INVEST, BDD acceptance criteria) and create them. Nothing is created until you click Create.
          </DialogDescription>
        </DialogHeader>

        {pinnedRev != null && (
          <div className="flex items-start gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/40 dark:text-amber-200">
            <Lock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>
              Spec locked and pinned to <span className="font-medium">revision {pinnedRev}</span>.
              Editing is blocked until you unlock it; re-opening Plan re-plans and re-pins to the
              latest revision.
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

        {plan && plan.enabled && (
          <div className="space-y-4">
            {plan.clarifying_questions.length > 0 && (
              <div className="rounded-md border bg-muted/30 p-3 text-sm">
                <div className="mb-2 flex items-center gap-1.5 font-medium">
                  <HelpCircle className="h-4 w-4" /> Clarifying questions (answering these improves the plan)
                </div>
                <div className="space-y-3">
                  {plan.clarifying_questions.map((q, i) => {
                    const text = typeof q === 'string' ? q : q.question;
                    const opts = typeof q === 'string' ? [] : (q.options || []);
                    const multi = typeof q === 'string' ? false : !!q.multi;
                    const st = qstate[i] || { selected: [], other: '', text: '' };
                    const setSt = (patch: Partial<typeof st>) =>
                      setQstate((v) => ({ ...v, [i]: { ...st, ...patch } }));
                    return (
                      <div key={i} className="space-y-1.5">
                        <div className="text-foreground">{text}{multi && <span className="ml-1 text-xs text-muted-foreground">(choose any)</span>}</div>
                        {opts.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {opts.map((opt) => {
                              const active = st.selected.includes(opt);
                              return (
                                <button
                                  key={opt}
                                  type="button"
                                  onClick={() => setSt({
                                    selected: multi
                                      ? (active ? st.selected.filter((x) => x !== opt) : [...st.selected, opt])
                                      : (active ? [] : [opt]),
                                  })}
                                  className={`rounded-full border px-2.5 py-1 text-xs transition-colors ${active ? 'border-primary bg-primary/10 text-primary' : 'bg-background hover:bg-muted'}`}
                                >
                                  {opt}
                                </button>
                              );
                            })}
                          </div>
                        )}
                        <input
                          type="text"
                          value={opts.length > 0 ? st.other : st.text}
                          onChange={(e) => setSt(opts.length > 0 ? { other: e.target.value } : { text: e.target.value })}
                          placeholder={opts.length > 0 ? 'Other / add detail…' : 'Type your answer…'}
                          className="w-full rounded-md border bg-background px-2 py-1 text-xs"
                        />
                      </div>
                    );
                  })}
                </div>
                <div className="mt-3 flex items-center justify-between gap-2">
                  <span className="text-xs text-muted-foreground">
                    {pendingAnswers.length > 0
                      ? `${pendingAnswers.length} answer${pendingAnswers.length > 1 ? 's' : ''} ready`
                      : 'Answer any that apply, then re-plan.'}
                  </span>
                  <Button size="sm" variant="outline" onClick={() => generate(collectAnswers())} disabled={streaming || pendingAnswers.length === 0}>
                    {streaming ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Sparkles className="mr-1.5 h-3.5 w-3.5" />}
                    Re-plan with answers
                  </Button>
                </div>
              </div>
            )}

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
            {plan.stories.length === 0 && plan.clarifying_questions.length > 0 && (
              <p className="text-sm text-muted-foreground">
                The spec is under-specified — answer the questions above and click “Re-plan with answers”.
              </p>
            )}
          </div>
        )}

        <DialogFooter>
          <Button variant="ghost" onClick={() => generate()} disabled={streaming || creating}>Re-generate</Button>
          <Button onClick={create} disabled={!plan?.enabled || creating || streaming}>
            {creating && <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />} Create issues
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
