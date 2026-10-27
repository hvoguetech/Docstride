'use client';

/**
 * Agent work journal on the issue page (docs/agent-work-journal-plan.md):
 *   • AgentActivityStrip — "agent-x · working on <step> (3/7) · updated 2m ago · run running"
 *   • PlanCard           — the issue's plan: progress bar, steps with status, comment on a step
 *   • JournalEntry       — timeline rendering for journal comments: progress (folded runs),
 *                          questions (answer with one click), answers, and "Addressed" marks.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { Bot, CheckCircle2, Circle, CircleDot, CircleSlash, MessageSquare, HelpCircle, ChevronDown, ChevronRight, Loader2 } from 'lucide-react';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { renderMarkdown } from '@/lib/render-markdown';

export interface AgentActivity {
  actor?: { username: string; type?: string } | null;
  summary: string;
  percent?: number | null;
  step?: { position: number; total: number; title: string; status: string } | null;
  updated_at?: string | null;
  run_status?: string | null;
}
interface PlanStep { id: string; position: number; title: string; detail?: string | null; status: string; updated_at?: string | null }
interface Plan {
  version: number;
  updated_at?: string | null;
  updated_by?: { username: string } | null;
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

export function AgentActivityStrip({ activity }: { activity?: AgentActivity | null }) {
  if (!activity) return null;
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border bg-muted/30 px-3 py-2 text-[13px]">
      <Bot className="h-4 w-4 text-indigo-600" />
      <span className="font-medium">{activity.actor?.username ?? 'agent'}</span>
      {activity.step ? (
        <span className="text-muted-foreground">
          · working on <span className="text-foreground">{activity.step.title}</span> ({activity.step.position}/{activity.step.total})
        </span>
      ) : (
        <span className="min-w-0 truncate text-muted-foreground">· {activity.summary}</span>
      )}
      {activity.percent != null && <span className="text-muted-foreground">· {activity.percent}%</span>}
      <span className="text-muted-foreground">· updated {ago(activity.updated_at)}</span>
      {activity.run_status && (
        <span className={cn('ml-auto text-[12px]', RUN_TONE[activity.run_status] ?? 'text-muted-foreground')}>run {activity.run_status}</span>
      )}
    </div>
  );
}

const STEP_ICON: Record<string, JSX.Element> = {
  done: <CheckCircle2 className="h-4 w-4 text-emerald-600" />,
  doing: <CircleDot className="h-4 w-4 text-indigo-600" />,
  skipped: <CircleSlash className="h-4 w-4 text-muted-foreground" />,
  pending: <Circle className="h-4 w-4 text-muted-foreground/60" />,
};

export function PlanCard({ owner, repo, issueNumber, stepComments, onCommented }: {
  owner: string; repo: string; issueNumber: number;
  stepComments: Record<string, JournalComment[]>;
  onCommented: () => void;
}) {
  const { data: plan } = useApi<Plan>(`/repos/${owner}/${repo}/issues/${issueNumber}/plan`);
  const [open, setOpen] = useState<string | null>(null);
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  if (!plan || !plan.steps.length) return null;
  const { done, total, skipped } = plan.rollup;
  const pct = total ? Math.round(((done + skipped) / total) * 100) : 0;

  const send = async (stepId: string) => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/comments`, {
        method: 'POST', body: JSON.stringify({ body: text.trim(), step_id: stepId }),
      });
      setText(''); setOpen(null); onCommented();
      toast.success('Comment sent — the agent sees it in its feedback');
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not comment');
    } finally { setBusy(false); }
  };

  return (
    <div className="rounded-lg border bg-card">
      <div className="flex items-center gap-3 border-b px-4 py-2.5">
        <span className="text-[13px] font-semibold">Plan</span>
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${pct}%` }} />
        </div>
        <span className="text-[12px] text-muted-foreground">{done}/{total} done</span>
      </div>
      <ol className="divide-y">
        {plan.steps.map((st) => {
          const comments = stepComments[st.id] ?? [];
          return (
            <li key={st.id} className={cn('px-4 py-2', st.status === 'doing' && 'bg-indigo-50/50 dark:bg-indigo-950/20')}>
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5">{STEP_ICON[st.status] ?? STEP_ICON.pending}</span>
                <div className="min-w-0 flex-1">
                  <div className={cn('text-[13.5px]', st.status === 'skipped' && 'text-muted-foreground line-through')}>
                    <span className="mr-1.5 text-muted-foreground">{st.position}.</span>{st.title}
                  </div>
                  {st.detail && <div className="mt-0.5 text-[12px] text-muted-foreground">{st.detail}</div>}
                  {comments.map((c) => (
                    <div key={c.id} className="mt-1.5 rounded border-l-2 border-primary/40 bg-muted/40 px-2 py-1 text-[12px]">
                      <span className="font-medium">{c.user.username}</span>: {c.body}
                      {c.addressed_at && <span className="ml-1.5 text-emerald-700">· addressed</span>}
                    </div>
                  ))}
                  {open === st.id && (
                    <div className="mt-2 flex gap-2">
                      <Input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder="Comment on this step…"
                        className="h-8 text-[13px]" onKeyDown={(e) => { if (e.key === 'Enter') void send(st.id); }} />
                      <Button size="sm" className="h-8" disabled={busy || !text.trim()} onClick={() => void send(st.id)}>
                        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Send'}
                      </Button>
                    </div>
                  )}
                </div>
                <button type="button" title="Comment on this step" onClick={() => { setOpen(open === st.id ? null : st.id); setText(''); }}
                  className="mt-0.5 text-muted-foreground hover:text-foreground">
                  <MessageSquare className="h-3.5 w-3.5" />
                  {comments.length > 0 && <span className="sr-only">{comments.length} comments</span>}
                </button>
              </div>
            </li>
          );
        })}
      </ol>
      <div className="border-t px-4 py-1.5 text-[11.5px] text-muted-foreground">
        v{plan.version}{plan.updated_by ? ` · updated ${ago(plan.updated_at)} by ${plan.updated_by.username}` : ''}
      </div>
    </div>
  );
}

/** A run of consecutive progress updates by one author, newest shown, older folded. */
export function ProgressGroup({ items }: { items: JournalComment[] }) {
  const [expanded, setExpanded] = useState(false);
  const newest = items[items.length - 1];
  const older = items.slice(0, -1);
  return (
    <div className="relative flex gap-3 py-2 pl-2 text-[13px]">
      <div className="z-10 flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-full bg-indigo-50 dark:bg-indigo-950/40">
        <Bot className="h-3.5 w-3.5 text-indigo-600" />
      </div>
      <div className="min-w-0 flex-1 pt-1.5">
        <div className="text-muted-foreground">
          <strong className="text-foreground">{newest.user.username}</strong> · progress · {ago(newest.createdAt)}
          {newest.meta?.percent != null && <> · {newest.meta.percent}%</>}
        </div>
        <div className="mt-0.5 text-foreground/90">{newest.body}</div>
        {older.length > 0 && (
          <button type="button" onClick={() => setExpanded(!expanded)} className="mt-1 inline-flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
            {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
            {older.length} earlier update{older.length === 1 ? '' : 's'}
          </button>
        )}
        {expanded && (
          <ul className="mt-1 space-y-1 border-l pl-3">
            {[...older].reverse().map((c) => (
              <li key={c.id} className="text-[12.5px] text-muted-foreground"><span className="mr-1.5">{ago(c.createdAt)}</span>{c.body}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export function QuestionCard({ owner, repo, issueNumber, q, answer, onAnswered }: {
  owner: string; repo: string; issueNumber: number; q: JournalComment; answer?: JournalComment; onAnswered: () => void;
}) {
  const [other, setOther] = useState('');
  const [busy, setBusy] = useState(false);
  const options: string[] = q.meta?.options ?? [];
  const answered = !!q.meta?.answered_by_comment_id || !!answer;
  const submit = async (choice?: string) => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/questions/${q.id}/answer`, {
        method: 'POST', body: JSON.stringify(choice ? { choice } : { text: other.trim() }),
      });
      toast.success('Answered — the agent will pick it up');
      onAnswered();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not answer');
    } finally { setBusy(false); }
  };
  return (
    <div className={cn('relative mb-4 rounded-lg border p-3', answered ? 'bg-card' : 'border-amber-300 bg-amber-50/60 dark:border-amber-700 dark:bg-amber-950/20')}>
      <div className="flex items-center gap-2 text-[13px]">
        <HelpCircle className="h-4 w-4 text-amber-600" />
        <strong>{q.user.username}</strong>
        <span className="text-muted-foreground">asked{q.meta?.notify ? ` ${q.meta.notify}` : ''} · {ago(q.createdAt)}</span>
        {!answered && <span className="ml-auto rounded-full bg-amber-100 px-2 py-0.5 text-[11px] text-amber-800 dark:bg-amber-900 dark:text-amber-200">waiting for an answer</span>}
      </div>
      <div className="prose prose-sm mt-1.5 max-w-none" dangerouslySetInnerHTML={{ __html: renderMarkdown(q.body || '') }} />
      {answered ? (
        <div className="mt-2 text-[13px]">
          <span className="text-muted-foreground">Answered{answer ? ` by ${answer.user.username}` : ''}: </span>
          <strong>{answer?.body ?? '—'}</strong>
        </div>
      ) : (
        <div className="mt-2 space-y-2">
          {options.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {options.map((o) => (
                <Button key={o} size="sm" variant="outline" disabled={busy} onClick={() => void submit(o)}>{o}</Button>
              ))}
            </div>
          )}
          {q.meta?.allow_other !== false && (
            <div className="flex gap-2">
              <Input value={other} onChange={(e) => setOther(e.target.value)} placeholder={options.length ? 'Or write your own answer…' : 'Your answer…'} className="h-8 text-[13px]" />
              <Button size="sm" className="h-8" disabled={busy || !other.trim()} onClick={() => void submit()}>Answer</Button>
            </div>
          )}
        </div>
      )}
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
