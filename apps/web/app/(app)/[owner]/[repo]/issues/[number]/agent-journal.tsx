'use client';

/**
 * Agent work journal on the issue page (docs/agent-work-journal-plan.md):
 *   • WorkCard        — one card: "waiting on you" banner, who's working + progress bar, and tabs for
 *                       the Plan (written by a person or an agent; edit, comment on steps),
 *                       Questions (both ways, answers threaded, accept / follow up) and Activity.
 *   • QuestionsPanel  — the Questions tab (also usable standalone)
 *   • AddressedMark   — "Addressed by <agent>" on a comment
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { Bot, CheckCircle2, Circle, CircleDot, CircleSlash, MessageSquare, HelpCircle, ChevronDown, ChevronRight, Loader2 } from 'lucide-react';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { renderMarkdown } from '@/lib/render-markdown';
import { RoundSummaryRow, WorkRoundHeader } from './round-rail';
import type { RoundSummary, RoundView } from './types';

export interface AgentActivity {
  actor?: { username: string; type?: string } | null;
  summary: string;
  percent?: number | null;
  step?: { position: number; total: number; title: string; status: string } | null;
  updated_at?: string | null;
  run_status?: string | null;
}
// One agent's latest update on this issue (several agents can report on one issue — agent-readiness M5).
export interface AgentLane {
  actor?: { username: string; type?: string } | null;
  summary: string;
  percent?: number | null;
  step?: { position: number; total: number; title: string; status: string } | null;
  updated_at?: string | null;
  holds_claim?: boolean;
}
interface PlanStep { id: string; position: number; title: string; detail?: string | null; status: string; updated_at?: string | null }
/** An earlier round's plan as it stood when that round ended — read-only (the plan per round, step 4). */
interface EarlierRoundPlan {
  id: string; number: number; outcome: string | null; done: number; total: number; skipped: number;
  /** `id` is the step's id while it lived — comments and progress lines point at it. Plans saved before ids were kept have none. */
  steps: { id?: string | null; position: number; title: string; detail?: string | null; status: string }[];
}

/**
 * One round's window in time. The journal (progress updates, questions) is one stream per issue; a round's
 * entries are the ones made between its opening and the next round's opening (docs/agent-loop-plan.md, step 4).
 */
export interface RoundSlot { id: string; number: number; opened_at: string | null; current: boolean }

export function roundSlots(round?: RoundView | null, rounds?: RoundSummary[]): RoundSlot[] {
  const out: RoundSlot[] = (rounds ?? []).map((r) => ({ id: r.id, number: r.number, opened_at: r.opened_at, current: false }));
  if (round && !out.some((s) => s.id === round.id)) out.push({ id: round.id, number: round.number, opened_at: round.opened_at, current: true });
  out.sort((a, b) => a.number - b.number);
  // A closed issue has no open round: its last round is the one to show first.
  if (out.length && !out.some((s) => s.current)) out[out.length - 1].current = true;
  return out;
}

/** The round an entry made at `iso` belongs to: the latest one opened by then (before the first round → round 1). */
export function slotOf(iso: string | null | undefined, slots: RoundSlot[]): RoundSlot {
  const t = iso ? new Date(iso).getTime() : NaN;
  if (Number.isNaN(t)) return slots.find((s) => s.current) ?? slots[slots.length - 1];
  let hit = slots[0];
  for (const s of slots) if (s.opened_at && new Date(s.opened_at).getTime() <= t) hit = s;
  return hit;
}
const OUTCOME_WORDS: Record<string, string> = {
  sent_back: 'sent back', check_failed: 'a check failed', accepted: 'accepted', superseded: 'replaced', handed_off: 'handed off',
};
interface Plan {
  /** The round whose plan `steps` is. */
  round?: { id: string; number: number; trigger?: string; goal?: string | null } | null;
  earlier_rounds?: EarlierRoundPlan[];
  version: number;
  updated_at?: string | null;
  updated_by?: { username: string; type?: string } | null;
  written_by?: { username: string; type?: string } | null;
  steps: PlanStep[];
  rollup: { total: number; done: number; doing: number; skipped: number; pending: number };
}
export interface JournalComment {
  id: string;
  kind?: string;
  body?: string;
  meta?: Record<string, any> | null;
  addressed_at?: string | null;
  addressed_by_id?: string | null;
  user: { username: string };
  createdAt: string;
}

function ago(iso?: string | null): string {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

const RUN_TONE: Record<string, string> = {
  running: 'text-emerald-600', paused: 'text-amber-600', stale: 'text-muted-foreground', completed: 'text-muted-foreground',
};

const STEP_ICON: Record<string, JSX.Element> = {
  done: <CheckCircle2 className="h-4 w-4 text-emerald-600" />,
  doing: <CircleDot className="h-4 w-4 text-indigo-600" />,
  skipped: <CircleSlash className="h-4 w-4 text-muted-foreground" />,
  pending: <Circle className="h-4 w-4 text-muted-foreground/60" />,
};

function who(u?: { username: string; type?: string } | null): string {
  if (!u) return 'someone';
  return `${u.username}${u.type === 'agent' ? ' (agent)' : ''}`;
}

type WorkTab = 'plan' | 'questions' | 'activity';

/**
 * The Work card — everything about who is doing the issue and how far along it is, in one place:
 * an attention banner when an agent is waiting on a person, a status line + progress bar, and tabs
 * for the Plan (written by a person or an agent), Questions (both ways) and Activity (progress log).
 */
export function WorkCard({ owner, repo, issueNumber, activity, lanes, progress, stepComments, onChanged, compactWhenEmpty, headerless, round, rounds }: {
  owner: string; repo: string; issueNumber: number;
  // Rounds (docs/agent-loop-plan.md, step 2): the round this work belongs to, and earlier rounds as one line each.
  round?: RoundView | null;
  rounds?: RoundSummary[];
  activity?: AgentActivity | null;
  lanes?: AgentLane[] | null;
  // Parent issues coordinated through subtasks: when nobody has planned / reported / asked on the
  // parent itself, show one line instead of an empty card (the Team card carries the work).
  compactWhenEmpty?: boolean;
  // The redesigned page shows whose turn it is in its own Next-up ledger: hide this card's banner
  // and status line and keep the plan / questions / activity tabs.
  headerless?: boolean;
  progress: JournalComment[];
  stepComments: Record<string, JournalComment[]>;
  onChanged: () => void;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;
  const { data: plan, refetch: refetchPlan } = useApi<Plan>(`${base}/plan`);
  const { data: qs, refetch: refetchQs } = useApi<QuestionList>(`${base}/questions`);
  const steps = plan?.steps ?? [];
  const questions = qs?.questions ?? [];
  const waitingOnPerson = questions.filter((q) => q.direction === 'to_person' && q.status === 'open');
  const openForAgent = questions.filter((q) => q.direction === 'to_agent' && (q.status === 'open' || q.status === 'needs_more')).length;
  const toAccept = questions.filter((q) => q.direction === 'to_agent' && q.status === 'answered').length;
  const [tab, setTab] = useState<WorkTab | null>(null);
  const current: WorkTab = tab ?? (waitingOnPerson.length || toAccept ? 'questions' : 'plan');

  const changed = () => { refetchPlan(); refetchQs(); onChanged(); };
  const [expanded, setExpanded] = useState(false);
  const empty = !activity && steps.length === 0 && questions.length === 0;
  if (compactWhenEmpty && empty && !expanded && plan && qs) {
    return (
      <div className="flex items-center gap-2 rounded-lg border bg-card px-4 py-2 text-[13px] text-muted-foreground">
        <Bot className="h-4 w-4" />
        <span>No one is working on this issue directly — its subtasks are tracked in the Team card above.</span>
        <button type="button" onClick={() => setExpanded(true)} className="ml-auto text-[12px] underline hover:text-foreground">
          Plan or ask here
        </button>
      </div>
    );
  }
  const r = plan?.rollup;
  const pct = r && r.total ? Math.round(((r.done + r.skipped) / r.total) * 100) : 0;
  // Activity and Questions show the current round first and fold earlier rounds' entries away.
  const slots = roundSlots(round, rounds);

  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      {round && <WorkRoundHeader round={round} />}
      {!headerless && waitingOnPerson.length > 0 && (
        <button type="button" onClick={() => setTab('questions')}
          className="flex w-full items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2 text-left text-[13px] text-amber-900 hover:bg-amber-100 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <HelpCircle className="h-4 w-4 shrink-0" />
          <span><strong>{waitingOnPerson[0].asked_by?.username ?? 'The agent'}</strong> is waiting on {waitingOnPerson[0].notify ?? 'you'} ·
            {' '}{waitingOnPerson.length} question{waitingOnPerson.length === 1 ? '' : 's'} to answer</span>
          <span className="ml-auto text-[12px] underline">Answer</span>
        </button>
      )}

      {/* One lane per agent when several reported on this issue (the status line shows the latest). */}
      {lanes && lanes.length > 1 && (
        <div className="space-y-1 border-b bg-muted/30 px-4 py-2">
          <p className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{lanes.length} agents reporting</p>
          {lanes.map((l) => (
            <div key={l.actor?.username ?? l.updated_at ?? l.summary} className="flex items-center gap-2 text-[12px]">
              <Bot className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
              <span className="font-medium">{l.actor?.username ?? 'agent'}</span>
              {l.holds_claim && <span className="rounded bg-indigo-50 px-1 text-[10px] text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300">owner</span>}
              <span className="min-w-0 truncate text-muted-foreground">
                {l.step ? <>on <span className="text-foreground">{l.step.title}</span> (step {l.step.position}/{l.step.total})</> : l.summary}
              </span>
              {l.percent != null && <span className="text-muted-foreground">{l.percent}%</span>}
              <span className="ml-auto shrink-0 text-muted-foreground">{ago(l.updated_at)}</span>
            </div>
          ))}
        </div>
      )}

      {/* Status line */}
      {!headerless && <div className="flex min-w-0 flex-nowrap items-center gap-x-2 px-4 py-2.5 text-[13px]">
        <Bot className={cn('h-4 w-4 shrink-0', activity ? 'text-indigo-600' : 'text-muted-foreground')} />
        {activity ? (
          <>
            <span className="shrink-0 font-medium">{activity.actor?.username ?? 'agent'}</span>
            <span className="min-w-0 truncate text-muted-foreground">
              {activity.step ? <>· on <span className="text-foreground">{activity.step.title}</span> (step {activity.step.position} of {activity.step.total})</> : <>· {activity.summary}</>}
              {' '}· updated {ago(activity.updated_at)}
            </span>
            {activity.run_status && <span className={cn('shrink-0 text-[12px]', RUN_TONE[activity.run_status] ?? 'text-muted-foreground')}>· run {activity.run_status}</span>}
          </>
        ) : (
          <span className="text-muted-foreground">No agent has reported progress on this yet.</span>
        )}
        {r && r.total > 0 && (
          <span className="ml-auto flex shrink-0 items-center gap-2">
            <span className="h-1.5 w-28 overflow-hidden rounded-full bg-muted">
              <span className="block h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${pct}%` }} />
            </span>
            <span className="text-[12px] text-muted-foreground">{r.done}/{r.total}</span>
          </span>
        )}
      </div>}

      {/* Tabs */}
      <div className="flex gap-1 border-y bg-muted/30 px-3">
        {([
          ['plan', 'Plan', r?.total ? `${r.done}/${r.total}` : null],
          ['questions', 'Questions', openForAgent + waitingOnPerson.length + toAccept || null],
          ['activity', 'Activity', progress.length || null],
        ] as [WorkTab, string, string | number | null][]).map(([k, label, badge]) => (
          <button key={k} type="button" onClick={() => setTab(k)}
            className={cn('-mb-px inline-flex items-center gap-1.5 border-b-2 px-2.5 py-1.5 text-[12.5px]',
              current === k ? 'border-primary font-medium text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground')}>
            {label}
            {badge != null && <span className="rounded-full bg-muted px-1.5 text-[10.5px] text-muted-foreground">{badge}</span>}
          </button>
        ))}
      </div>

      {current === 'plan' && (
        <PlanTab owner={owner} repo={repo} issueNumber={issueNumber} plan={plan ?? null} progress={progress}
          stepComments={stepComments} onChanged={changed} />
      )}
      {current === 'questions' && <QuestionsPanel embedded owner={owner} repo={repo} issueNumber={issueNumber} onChanged={changed} slots={slots} />}
      {current === 'activity' && <ActivityTab progress={progress} steps={steps} earlier={plan?.earlier_rounds} slots={slots} />}
      {rounds && rounds.length > 0 && (
        <ul aria-label="Earlier rounds" className="divide-y border-t">
          {rounds.map((r) => <RoundSummaryRow key={r.id} r={r} />)}
        </ul>
      )}
    </div>
  );
}

export function PlanTab({ owner, repo, issueNumber, plan, progress, stepComments, onChanged }: {
  owner: string; repo: string; issueNumber: number; plan: Plan | null; progress: JournalComment[];
  stepComments: Record<string, JournalComment[]>; onChanged: () => void;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;
  const steps = plan?.steps ?? [];
  const [editing, setEditing] = useState(false);
  const [rows, setRows] = useState<string[]>([]);
  const [showDone, setShowDone] = useState(false);
  const [openRound, setOpenRound] = useState<string | null>(null);
  const [commentFor, setCommentFor] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);

  const latestByStep: Record<string, JournalComment> = {};
  for (const p of progress) if (p.meta?.step_id) latestByStep[p.meta.step_id] = p;

  const startEdit = () => { setRows(steps.length ? steps.map((s) => s.title) : ['']); setEditing(true); };
  const save = async () => {
    const titles = rows.map((t) => t.trim()).filter(Boolean);
    if (!titles.length) { toast.error('Add at least one step'); return; }
    setBusy(true);
    try {
      await apiFetch(`${base}/plan`, { method: 'PUT', body: JSON.stringify({ steps: titles.map((title) => ({ title })), expected_version: plan?.version ?? 0 }) });
      toast.success('Plan saved — steps you kept keep their progress');
      setEditing(false); onChanged();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not save the plan'); }
    finally { setBusy(false); }
  };
  const sendComment = async (stepId: string) => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      await apiFetch(`${base}/comments`, { method: 'POST', body: JSON.stringify({ body: text.trim(), step_id: stepId }) });
      setText(''); setCommentFor(null); onChanged();
      toast.success('Comment sent — the agent sees it in its feedback');
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not comment'); }
    finally { setBusy(false); }
  };

  if (editing) {
    const move = (i: number, d: number) => { const r = [...rows]; const j = i + d; if (j < 0 || j >= r.length) return; [r[i], r[j]] = [r[j], r[i]]; setRows(r); };
    return (
      <div className="space-y-2 px-4 py-3">
        {rows.map((t, i) => (
          <div key={i} className="flex items-center gap-1.5">
            <span className="w-5 text-right text-[12px] text-muted-foreground">{i + 1}.</span>
            <Input value={t} autoFocus={i === rows.length - 1 && !t} onChange={(e) => { const r = [...rows]; r[i] = e.target.value; setRows(r); }}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); const r = [...rows]; r.splice(i + 1, 0, ''); setRows(r); } }}
              placeholder="Describe a step" className="h-8 text-[13px]" />
            <button type="button" title="Move up" onClick={() => move(i, -1)} className="px-1 text-muted-foreground hover:text-foreground">↑</button>
            <button type="button" title="Move down" onClick={() => move(i, 1)} className="px-1 text-muted-foreground hover:text-foreground">↓</button>
            <button type="button" title="Remove" onClick={() => setRows(rows.filter((_, j) => j !== i))} className="px-1 text-muted-foreground hover:text-red-600">×</button>
          </div>
        ))}
        <div className="flex items-center gap-2 pt-1">
          <Button size="sm" variant="outline" className="h-7" onClick={() => setRows([...rows, ''])}>+ Add step</Button>
          <Button size="sm" className="h-7" disabled={busy} onClick={() => void save()}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save plan'}</Button>
          <Button size="sm" variant="ghost" className="h-7" onClick={() => setEditing(false)}>Cancel</Button>
          <span className="text-[11.5px] text-muted-foreground">Agents and people share one plan; steps you keep keep their status.</span>
        </div>
      </div>
    );
  }

  const round = plan?.round ?? null;
  const earlier = plan?.earlier_rounds ?? [];
  // From round 2 on, say whose plan this is, and let the earlier rounds' final plans be read (not edited).
  const heading = round && round.number > 1 ? (
    <div className="flex items-baseline gap-2 border-b bg-muted/20 px-4 py-1.5">
      <h3 className="text-[12.5px] font-semibold">Round {round.number} plan</h3>
      <span className="text-[11.5px] text-muted-foreground">what is left from the earlier rounds, plus whatever is added</span>
    </div>
  ) : null;
  // Comments stay with their step after the round closes: under that round's plan when the snapshot knows the
  // step, and in a section of their own when it does not (a step removed from the plan, or a plan saved before
  // snapshots kept step ids). Wait for the plan to load, or every comment would look orphaned for a moment.
  const knownIds = new Set<string>([...steps.map((s) => s.id), ...earlier.flatMap((e) => e.steps.map((s) => s.id).filter((i): i is string => !!i))]);
  // A step can sit in several rounds' records (it was carried over each time). Its comments belong with the last
  // round that recorded it, unless it is still in the live plan, where they already show on the step itself.
  const liveIds = new Set(steps.map((s) => s.id));
  const homeOf = new Map<string, string>();
  for (const e of earlier) for (const st of e.steps) if (st.id && !liveIds.has(st.id) && !homeOf.has(st.id)) homeOf.set(st.id, e.id);
  const commentsAt = (e: EarlierRoundPlan, stepId?: string | null) => (stepId && homeOf.get(stepId) === e.id ? stepComments[stepId] ?? [] : []);
  const orphans = plan
    ? Object.entries(stepComments).filter(([id]) => !knownIds.has(id)).flatMap(([, cs]) => cs)
        .sort((a, b) => new Date(a.createdAt).getTime() - new Date(b.createdAt).getTime())
    : [];
  const orphanBlock = orphans.length > 0 ? (
    <section aria-label="Comments on steps no longer in the plan" className="border-t px-4 py-2">
      <h4 className="text-[11.5px] font-medium text-muted-foreground">
        {orphans.length} comment{orphans.length === 1 ? '' : 's'} on steps no longer in the plan
      </h4>
      {orphans.map((c) => <StepCommentLine key={c.id} c={c} />)}
    </section>
  ) : null;
  const earlierRounds = earlier.length > 0 ? (
    <ul aria-label="Earlier rounds’ plans" className="divide-y border-t">
      {earlier.map((e) => {
        const open = openRound === e.id;
        const noted = e.steps.reduce((n, s) => n + commentsAt(e, s.id).length, 0);
        return (
          <li key={e.id}>
            <button type="button" aria-expanded={open} onClick={() => setOpenRound(open ? null : e.id)}
              className="flex w-full items-center gap-1.5 px-4 py-1.5 text-left text-[12px] text-muted-foreground hover:text-foreground">
              {open ? <ChevronDown aria-hidden className="h-3 w-3" /> : <ChevronRight aria-hidden className="h-3 w-3" />}
              <span className="font-semibold text-foreground">Round {e.number}</span>
              <span>· {e.done} of {e.total} step{e.total === 1 ? '' : 's'} done{e.outcome && OUTCOME_WORDS[e.outcome] ? ` · ${OUTCOME_WORDS[e.outcome]}` : ''}</span>
              {noted > 0 && <span>· {noted} comment{noted === 1 ? '' : 's'}</span>}
            </button>
            {open && (
              <ol aria-label={`Round ${e.number} plan`} className="space-y-1 px-4 pb-2.5 pl-9">
                {e.steps.map((s) => (
                  <li key={s.position} className="flex items-start gap-2 text-[12.5px]">
                    <span className="mt-0.5">{STEP_ICON[s.status] ?? STEP_ICON.pending}</span>
                    <span className="min-w-0 flex-1">
                      <span className={cn(s.status === 'skipped' && 'text-muted-foreground line-through')}>
                        <span className="mr-1 text-muted-foreground">{s.position}.</span>{s.title}
                      </span>
                      {commentsAt(e, s.id).map((c) => <StepCommentLine key={c.id} c={c} />)}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </li>
        );
      })}
    </ul>
  ) : null;

  if (!steps.length) {
    return (
      <div>
        {heading}
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-4 text-[13px] text-muted-foreground">
          <span>
            {round && round.number > 1 && earlier.length > 0
              ? `Round ${round.number} has no plan yet — what the earlier rounds planned is finished. Write one, or the agent will add its plan here.`
              : 'No plan yet. Write one, or the agent will publish its plan here when it starts.'}
          </span>
          <Button size="sm" variant="outline" className="h-7" onClick={startEdit}>Write a plan</Button>
        </div>
        {orphanBlock}
        {earlierRounds}
      </div>
    );
  }

  const done = steps.filter((s) => s.status === 'done' || s.status === 'skipped');
  const rest = steps.filter((s) => s.status !== 'done' && s.status !== 'skipped');
  const visible = showDone ? steps : rest;

  return (
    <div>
      {heading}
      {done.length > 0 && (
        <button type="button" onClick={() => setShowDone(!showDone)}
          className="flex w-full items-center gap-1.5 border-b px-4 py-1.5 text-left text-[12px] text-muted-foreground hover:text-foreground">
          {showDone ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> {done.length} step{done.length === 1 ? '' : 's'} done{showDone ? '' : ' — show'}
        </button>
      )}
      <ol className="divide-y">
        {visible.map((st) => {
          const comments = stepComments[st.id] ?? [];
          const latest = latestByStep[st.id];
          return (
            <li key={st.id} className={cn('px-4 py-2', st.status === 'doing' && 'bg-indigo-50/60 dark:bg-indigo-950/20')}>
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5">{STEP_ICON[st.status] ?? STEP_ICON.pending}</span>
                <div className="min-w-0 flex-1">
                  <div className={cn('text-[13.5px]', st.status === 'skipped' && 'text-muted-foreground line-through', st.status === 'doing' && 'font-medium')}>
                    <span className="mr-1.5 font-normal text-muted-foreground">{st.position}.</span>{st.title}
                  </div>
                  {st.detail && <div className="mt-0.5 text-[12px] text-muted-foreground">{st.detail}</div>}
                  {st.status === 'doing' && latest && (
                    <div className="mt-1 text-[12px] text-indigo-900/80 dark:text-indigo-200/80">
                      <Bot className="mr-1 inline h-3 w-3" />{latest.body} <span className="text-muted-foreground">· {ago(latest.createdAt)}</span>
                    </div>
                  )}
                  {comments.map((c) => <StepCommentLine key={c.id} c={c} />)}
                  {commentFor === st.id && (
                    <div className="mt-2 flex gap-2">
                      <Input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Comment on this step…"
                        className="h-8 text-[13px]" onKeyDown={(e) => { if (e.key === 'Enter') void sendComment(st.id); }} />
                      <Button size="sm" className="h-8" disabled={busy || !text.trim()} onClick={() => void sendComment(st.id)}>Send</Button>
                    </div>
                  )}
                </div>
                <button type="button" title="Comment on this step" onClick={() => { setCommentFor(commentFor === st.id ? null : st.id); setText(''); }}
                  className="mt-0.5 flex items-center gap-0.5 text-[11px] text-muted-foreground hover:text-foreground">
                  <MessageSquare className="h-3.5 w-3.5" />{comments.length > 0 && comments.length}
                </button>
              </div>
            </li>
          );
        })}
      </ol>
      <div className="flex flex-wrap items-center gap-x-1.5 border-t px-4 py-1.5 text-[11.5px] text-muted-foreground">
        <span>Plan by {who(plan?.written_by)}</span>
        {plan?.updated_by && plan.updated_by.username !== plan.written_by?.username && <span>· last updated by {who(plan.updated_by)}</span>}
        <span>· {ago(plan?.updated_at)} · v{plan?.version}</span>
        <button type="button" onClick={startEdit} className="ml-auto text-foreground/80 underline-offset-2 hover:underline">Edit plan</button>
      </div>
      {orphanBlock}
      {earlierRounds}
    </div>
  );
}

/** One comment on a plan step (live, in an earlier round's plan, or on a step that is gone). */
function StepCommentLine({ c }: { c: JournalComment }) {
  return (
    <div className="mt-1.5 rounded border-l-2 border-primary/40 bg-muted/40 px-2 py-1 text-[12px]">
      <span className="font-medium">{c.user.username}</span>: {c.body}
      {c.addressed_at && <span className="ml-1.5 text-emerald-700">· addressed</span>}
    </div>
  );
}

/** "step 2: Title" for a live step; "round 1 · step 2: Title" for one that finished in an earlier round. */
function stepLabel(id: string | undefined, steps: PlanStep[], earlier: EarlierRoundPlan[]): string {
  if (!id) return '';
  const live = steps.find((s) => s.id === id);
  if (live) return `step ${live.position}: ${live.title}`;
  for (const e of earlier) {
    const old = e.steps.find((s) => s.id === id);
    if (old) return `round ${e.number} · step ${old.position}: ${old.title}`;
  }
  return '';
}

/** The line above a round's entries in the Activity and Questions tabs. Current / always-open rounds are plain; the rest fold. */
function RoundGroupHead({ slot, count, noun, open, collapsible, onToggle }: {
  slot: RoundSlot; count: number; noun: string; open: boolean; collapsible: boolean; onToggle: () => void;
}) {
  const text = (
    <>
      <span className="font-semibold text-foreground">Round {slot.number}</span>
      <span>{slot.current ? ' · current' : ''} · {count} {noun}{count === 1 ? '' : 's'}</span>
    </>
  );
  const cls = 'flex w-full items-center gap-1.5 bg-muted/20 px-4 py-1.5 text-left text-[12px] text-muted-foreground';
  if (!collapsible) return <h3 className={cls}>{text}</h3>;
  return (
    <button type="button" aria-expanded={open} onClick={onToggle} className={cn(cls, 'hover:text-foreground')}>
      {open ? <ChevronDown aria-hidden className="h-3 w-3" /> : <ChevronRight aria-hidden className="h-3 w-3" />}
      {text}
    </button>
  );
}

export function ActivityTab({ progress, steps, earlier = [], slots = [] }: {
  progress: JournalComment[]; steps: PlanStep[]; earlier?: EarlierRoundPlan[]; slots?: RoundSlot[];
}) {
  const [openRounds, setOpenRounds] = useState<Set<string>>(new Set());
  if (!progress.length) return <div className="px-4 py-4 text-[13px] text-muted-foreground">No progress updates yet.</div>;
  const line = (p: JournalComment) => {
    const label = stepLabel(p.meta?.step_id, steps, earlier);
    return (
      <li key={p.id} className="flex gap-2.5 px-4 py-2 text-[13px]">
        <Bot className="mt-0.5 h-3.5 w-3.5 shrink-0 text-indigo-600" />
        <div className="min-w-0 flex-1">
          <div>{p.body}</div>
          <div className="mt-0.5 text-[11.5px] text-muted-foreground">
            {p.user.username} · {ago(p.createdAt)}{label ? ` · ${label}` : ''}{p.meta?.percent != null ? ` · ${p.meta.percent}%` : ''}
          </div>
        </div>
      </li>
    );
  };
  // One round (or an API that sends no rounds): one list, newest first.
  if (slots.length < 2) return <ul className="max-h-[360px] divide-y overflow-y-auto">{[...progress].reverse().map(line)}</ul>;

  const groups = slots.map((slot) => ({ slot, items: progress.filter((p) => slotOf(p.createdAt, slots).id === slot.id) }))
    .reverse().filter((g) => g.slot.current || g.items.length > 0);
  return (
    <div className="max-h-[360px] overflow-y-auto">
      {groups.map(({ slot, items }) => {
        const open = slot.current || openRounds.has(slot.id);
        return (
          <section key={slot.id} aria-label={`Round ${slot.number} activity`} className="border-b last:border-b-0">
            <RoundGroupHead slot={slot} count={items.length} noun="update" open={open} collapsible={!slot.current}
              onToggle={() => setOpenRounds((prev) => { const n = new Set(prev); if (n.has(slot.id)) n.delete(slot.id); else n.add(slot.id); return n; })} />
            {open && (items.length
              ? <ul className="divide-y">{[...items].reverse().map(line)}</ul>
              : <div className="px-4 py-3 text-[12.5px] text-muted-foreground">No updates in this round yet.</div>)}
          </section>
        );
      })}
    </div>
  );
}

/** Small "Addressed by <agent>" mark for a comment an agent dealt with. */
export function AddressedMark({ by }: { by?: string | null }) {
  return (
    <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">
      <CheckCircle2 className="h-3 w-3" /> Addressed{by ? ` by ${by}` : ''}
    </span>
  );
}

// ── Questions panel (both directions) ────────────────────────────────────────────

interface ThreadItem { id: string; kind: string; body: string; author?: { username: string } | null; created_at?: string | null }
interface QuestionView {
  id: string; question: string; direction: 'to_agent' | 'to_person'; status: 'open' | 'answered' | 'needs_more' | 'resolved';
  asked_by?: { username: string; type?: string } | null; asked_at?: string | null; options: string[]; allow_other: boolean;
  notify?: string | null; accepted_answer_id?: string | null; resolved_by?: string | null; thread: ThreadItem[];
}
interface QuestionList { counts: Record<string, number>; questions: QuestionView[] }

const Q_STATUS: Record<string, { label: string; cls: string }> = {
  open: { label: 'Open', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-900 dark:text-amber-200' },
  needs_more: { label: 'Needs more', cls: 'bg-orange-100 text-orange-800 dark:bg-orange-900 dark:text-orange-200' },
  answered: { label: 'Answered', cls: 'bg-sky-100 text-sky-800 dark:bg-sky-900 dark:text-sky-200' },
  resolved: { label: 'Resolved', cls: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900 dark:text-emerald-200' },
};
type QTab = 'all' | 'open' | 'answered' | 'resolved';

export function QuestionsPanel({ owner, repo, issueNumber, onChanged, embedded = false, slots = [] }: {
  owner: string; repo: string; issueNumber: number; onChanged: () => void;
  /** Inside the Work card: no outer border/title. */
  embedded?: boolean;
  /** The issue's rounds: with two or more, questions are grouped under the round they were asked in. */
  slots?: RoundSlot[];
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/questions`;
  const { data, refetch } = useApi<QuestionList>(base);
  const [tab, setTab] = useState<QTab>('all');
  const [asking, setAsking] = useState(false);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState<string | null>(null);
  const [followFor, setFollowFor] = useState<string | null>(null);
  const [followText, setFollowText] = useState('');
  const [otherText, setOtherText] = useState<Record<string, string>>({});
  const [openGroups, setOpenGroups] = useState<Set<string>>(new Set());

  const questions = data?.questions ?? [];
  const counts = data?.counts ?? {};
  const total = counts.total ?? 0;
  const done = counts.resolved ?? 0;
  const shown = questions.filter((q) =>
    tab === 'all' ? true : tab === 'open' ? (q.status === 'open' || q.status === 'needs_more') : q.status === tab);

  const act = async (key: string, path: string, body: unknown, ok: string) => {
    setBusy(key);
    try {
      await apiFetch(path, { method: 'POST', body: JSON.stringify(body) });
      toast.success(ok);
      refetch(); onChanged();
      return true;
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Something went wrong');
      return false;
    } finally { setBusy(null); }
  };

  const lines = draft.split('\n').map((l) => l.replace(/^\s*(?:[-*•]|\d+[.)])\s*/, '').trim()).filter(Boolean);
  const ask = async () => {
    if (!lines.length) return;
    if (await act('ask', base, { questions: lines, to: 'agent' }, `Asked ${lines.length} question${lines.length === 1 ? '' : 's'}`)) {
      setDraft(''); setAsking(false); setTab('open');
    }
  };
  const sendFollowUp = async (qid: string) => {
    if (!followText.trim()) return;
    if (await act(qid, `${base}/${qid}/follow-up`, { text: followText.trim() }, 'Sent back to the agent')) setFollowFor(null);
  };

  // One question: its text, thread, and what can be done next. Shared by the flat list and the per-round groups.
  const renderQ = (q: QuestionView) => {
    const st = Q_STATUS[q.status] ?? Q_STATUS.open;
    const answers = q.thread.filter((t) => t.kind === 'answer');
    const toAgent = q.direction === 'to_agent';
    return (
      <li key={q.id} className="px-4 py-3">
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <div className="text-[11.5px] text-muted-foreground">
              {toAgent ? <>{q.asked_by?.username ?? 'Someone'} asked the agent</> : <>{q.asked_by?.username ?? 'Agent'} asked {q.notify ?? 'a person'}</>}
              {' · '}{ago(q.asked_at)}
            </div>
            <div className="mt-0.5 text-[14px] font-medium">{q.question}</div>
          </div>
          <span className={cn('shrink-0 rounded-full px-2 py-0.5 text-[11px]', st.cls)}>{st.label}</span>
        </div>

        {q.thread.length > 0 && (
          <div className="mt-2 space-y-1.5 border-l-2 pl-3">
            {q.thread.map((t) => {
              const accepted = t.id === q.accepted_answer_id;
              return (
                <div key={t.id} className={cn('rounded-md px-2.5 py-1.5 text-[13px]', t.kind === 'followup' ? 'bg-orange-50/70 dark:bg-orange-950/20' : accepted ? 'bg-emerald-50/70 dark:bg-emerald-950/20' : 'bg-muted/40')}>
                  <div className="mb-0.5 flex items-center gap-1.5 text-[11.5px] text-muted-foreground">
                    <span className="font-medium text-foreground">{t.author?.username ?? '—'}</span>
                    <span>{t.kind === 'followup' ? 'follow-up' : 'answered'} · {ago(t.created_at)}</span>
                    {accepted && <span className="inline-flex items-center gap-0.5 text-emerald-700"><CheckCircle2 className="h-3 w-3" /> accepted{q.resolved_by ? ` by ${q.resolved_by}` : ''}</span>}
                  </div>
                  <div className="prose prose-sm max-w-none" dangerouslySetInnerHTML={{ __html: renderMarkdown(t.body || '') }} />
                </div>
              );
            })}
          </div>
        )}

        {toAgent && q.status === 'answered' && (
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button size="sm" className="h-7 gap-1" disabled={busy === q.id}
              onClick={() => void act(q.id, `${base}/${q.id}/resolve`, { answer_id: answers[answers.length - 1]?.id }, 'Accepted — question resolved')}>
              <CheckCircle2 className="h-3.5 w-3.5" /> Accept answer
            </Button>
            <Button size="sm" variant="outline" className="h-7" onClick={() => { setFollowFor(followFor === q.id ? null : q.id); setFollowText(''); }}>Ask follow-up</Button>
          </div>
        )}
        {toAgent && (q.status === 'open' || q.status === 'needs_more') && (
          <div className="mt-2 text-[12px] text-muted-foreground">Waiting for the agent to answer.</div>
        )}
        {followFor === q.id && (
          <div className="mt-2 flex gap-2">
            <Input autoFocus value={followText} onChange={(e) => setFollowText(e.target.value)} placeholder="What else do you need to know?" className="h-8 text-[13px]"
              onKeyDown={(e) => { if (e.key === 'Enter') void sendFollowUp(q.id); }} />
            <Button size="sm" className="h-8" disabled={busy === q.id || !followText.trim()} onClick={() => void sendFollowUp(q.id)}>Send</Button>
          </div>
        )}
        {!toAgent && q.status === 'open' && (
          <div className="mt-2 space-y-2">
            {q.options.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {q.options.map((o) => (
                  <Button key={o} size="sm" variant="outline" className="h-7" disabled={busy === q.id}
                    onClick={() => void act(q.id, `${base}/${q.id}/answer`, { choice: o }, 'Answered — the agent will pick it up')}>{o}</Button>
                ))}
              </div>
            )}
            {q.allow_other && (
              <div className="flex gap-2">
                <Input value={otherText[q.id] ?? ''} onChange={(e) => setOtherText({ ...otherText, [q.id]: e.target.value })}
                  placeholder={q.options.length ? 'Or write your own answer…' : 'Your answer…'} className="h-8 text-[13px]" />
                <Button size="sm" className="h-8" disabled={busy === q.id || !(otherText[q.id] ?? '').trim()}
                  onClick={() => void act(q.id, `${base}/${q.id}/answer`, { text: (otherText[q.id] ?? '').trim() }, 'Answered — the agent will pick it up')}>Answer</Button>
              </div>
            )}
          </div>
        )}
      </li>
    );
  };
  const needsAction = (q: QuestionView) =>
    q.status === 'open' || q.status === 'needs_more' || (q.direction === 'to_agent' && q.status === 'answered');
  const grouped = slots.length >= 2;
  const groups = grouped
    ? slots.map((slot) => ({ slot, qs: shown.filter((q) => slotOf(q.asked_at, slots).id === slot.id) })).reverse().filter((g) => g.qs.length > 0)
    : [];

  if (!total && !asking) {
    return (
      <div className={cn('flex items-center justify-between px-4 py-2.5 text-[13px] text-muted-foreground', !embedded && 'rounded-lg border border-dashed')}>
        <span>No questions yet. Ask the agent working on this issue — one question per line.</span>
        <Button size="sm" variant="outline" className="h-7" onClick={() => setAsking(true)}>Ask the agent</Button>
      </div>
    );
  }

  return (
    <div className={cn(!embedded && 'rounded-lg border bg-card')}>
      <div className="flex flex-wrap items-center gap-3 border-b px-4 py-2">
        {!embedded && <HelpCircle className="h-4 w-4 text-amber-600" />}
        {!embedded && <span className="text-[13px] font-semibold">Questions</span>}
        {total > 0 && <span className="text-[12px] text-muted-foreground">{done} of {total} resolved</span>}
        <div className="ml-2 flex gap-0.5 rounded-md bg-muted/60 p-0.5">
          {([['all', 'All'], ['open', `Open ${(counts.open ?? 0) + (counts.needs_more ?? 0)}`], ['answered', `Answered ${counts.answered ?? 0}`], ['resolved', `Resolved ${counts.resolved ?? 0}`]] as [QTab, string][]).map(([k, l]) => (
            <button key={k} type="button" onClick={() => setTab(k)}
              className={cn('rounded px-2 py-0.5 text-[12px]', tab === k ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground')}>{l}</button>
          ))}
        </div>
        <Button size="sm" variant="outline" className="ml-auto h-7" onClick={() => setAsking(!asking)}>Ask the agent</Button>
      </div>

      {asking && (
        <div className="space-y-2 border-b bg-muted/20 px-4 py-3">
          <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={4} autoFocus
            placeholder={'One question per line, e.g.\nWhich database will this use?\nHow is pagination handled?'}
            className="w-full rounded-md border bg-background px-3 py-2 text-[13px]" />
          <div className="flex items-center gap-2">
            <Button size="sm" className="h-8" disabled={busy === 'ask' || !lines.length} onClick={() => void ask()}>
              {busy === 'ask' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : `Ask ${lines.length > 1 ? `${lines.length} questions` : ''}`.trim()}
            </Button>
            <span className="text-[11.5px] text-muted-foreground">Each line becomes its own question. The agent answers each one; you accept or ask a follow-up.</span>
          </div>
        </div>
      )}

      {grouped ? (
        <div>
          {groups.map(({ slot, qs }) => {
            // The current round, a round with something still waiting on someone, and any filtered view stay open.
            const pinned = slot.current || tab !== 'all' || qs.some(needsAction);
            const open = pinned || openGroups.has(slot.id);
            return (
              <section key={slot.id} aria-label={`Round ${slot.number} questions`} className="border-b last:border-b-0">
                <RoundGroupHead slot={slot} count={qs.length} noun="question" open={open} collapsible={!pinned}
                  onToggle={() => setOpenGroups((prev) => { const n = new Set(prev); if (n.has(slot.id)) n.delete(slot.id); else n.add(slot.id); return n; })} />
                {open && <ul className="divide-y">{qs.map(renderQ)}</ul>}
              </section>
            );
          })}
          {!groups.length && <div className="px-4 py-4 text-center text-[12.5px] text-muted-foreground">Nothing here.</div>}
        </div>
      ) : (
        <ul className="divide-y">
          {shown.map(renderQ)}
          {!shown.length && <li className="px-4 py-4 text-center text-[12.5px] text-muted-foreground">Nothing here.</li>}
        </ul>
      )}
    </div>
  );
}
