'use client';

/**
 * Team card (docs/agent-readiness-plan.md, M5) — on a parent issue split into subtasks, one lane per
 * subtask: which agent has it, its plan step, the latest progress, whether it's waiting on a person,
 * blocked or stuck, and its PRs. Refreshes every 15 s so a multi-agent run can be watched live.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { AlertTriangle, Bot, CheckCircle2, CircleDot, Clock, GitPullRequest, HelpCircle, Loader2, Pause, User, Users } from 'lucide-react';
import { HandTo, type HandoffTargets } from './hand-to';
import { useIssueKey, issueHref } from '@/lib/issue-key';

interface Lane {
  issue_number: number;
  title: string;
  state: 'working' | 'waiting_on_people' | 'blocked' | 'stuck' | 'dev_done' | 'closed' | 'assigned' | 'unclaimed';
  agent: { username: string; type: string } | null;
  // The subtask's own person (first human assignee) and who its open question is waiting on.
  owner?: { username: string; type: string } | null;
  waiting_on?: string | null;
  claimed?: boolean;
  plan: { total: number; done: number } | null;
  current_step: { title: string; position: number } | null;
  latest: { summary: string; percent?: number | null; at?: string | null; run_status?: string | null } | null;
  questions_waiting_on_people: number;
  questions_for_agent: number;
  prs: { number: number; url: string; state: string }[];
  stale_outputs: number;
  stuck: boolean;
}

interface Team {
  parent: number;
  lanes: Lane[];
  rollup: { total: number; done: number; working: number; waiting_on_people: number; blocked: number; stuck: number; unclaimed: number; agents: number; percent: number };
}

const STATE: Record<Lane['state'], { label: string; tone: string; icon: JSX.Element }> = {
  working: { label: 'Working', tone: 'text-indigo-700 bg-indigo-50 dark:bg-indigo-950/40 dark:text-indigo-300', icon: <CircleDot className="h-3 w-3" /> },
  waiting_on_people: { label: 'Waiting on a person', tone: 'text-amber-800 bg-amber-50 dark:bg-amber-950/40 dark:text-amber-300', icon: <HelpCircle className="h-3 w-3" /> },
  blocked: { label: 'Blocked', tone: 'text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300', icon: <Pause className="h-3 w-3" /> },
  stuck: { label: 'No update 30m+', tone: 'text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300', icon: <AlertTriangle className="h-3 w-3" /> },
  dev_done: { label: 'Dev done', tone: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 dark:text-emerald-300', icon: <CheckCircle2 className="h-3 w-3" /> },
  closed: { label: 'Closed', tone: 'text-emerald-700 bg-emerald-50 dark:bg-emerald-950/40 dark:text-emerald-300', icon: <CheckCircle2 className="h-3 w-3" /> },
  assigned: { label: 'Assigned', tone: 'text-muted-foreground bg-muted', icon: <Clock className="h-3 w-3" /> },
  unclaimed: { label: 'Unclaimed', tone: 'text-muted-foreground bg-muted', icon: <Clock className="h-3 w-3" /> },
};

function ago(iso?: string | null) {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function TeamCard({ owner, repo, issueNumber, targets, onChanged }: {
  owner: string; repo: string; issueNumber: number;
  // When given (the redesigned page), each lane gets a "Hand to…" control.
  targets?: HandoffTargets; onChanged?: () => void;
}) {
  const issueKeyOf = useIssueKey();
  const [team, setTeam] = useState<Team | null>(null);
  const load = useCallback(async () => {
    try { setTeam(await apiFetch<Team>(`/repos/${owner}/${repo}/issues/${issueNumber}/team`)); } catch { /* keep last */ }
  }, [owner, repo, issueNumber]);
  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  if (!team) {
    return <div className="flex items-center gap-2 rounded-lg border p-3 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading team…</div>;
  }
  if (team.lanes.length === 0) return null;
  const r = team.rollup;

  return (
    <div className="overflow-hidden rounded-lg border bg-card">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2.5 text-[13px]">
        <Users className="h-4 w-4 text-indigo-600" />
        <span className="font-medium">Team</span>
        <span className="text-muted-foreground">
          {r.agents} agent{r.agents === 1 ? '' : 's'} · {r.done}/{r.total} done
          {r.working ? ` · ${r.working} working` : ''}
          {r.waiting_on_people ? ` · ${r.waiting_on_people} waiting on you` : ''}
          {r.stuck ? ` · ${r.stuck} stuck` : ''}
          {r.blocked ? ` · ${r.blocked} blocked` : ''}
          {r.unclaimed ? ` · ${r.unclaimed} not started` : ''}
        </span>
        <span className="ml-auto flex items-center gap-2">
          <span className="h-1.5 w-28 overflow-hidden rounded-full bg-muted">
            <span className="block h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${r.percent}%` }} />
          </span>
          <span className="text-[12px] text-muted-foreground">{r.percent}%</span>
        </span>
      </div>
      <ul className="divide-y">
        {team.lanes.map((l) => {
          const st = STATE[l.state];
          return (
            <li key={l.issue_number} className="px-4 py-2.5 text-[13px]">
              <div className="flex flex-wrap items-center gap-2">
                <Link href={issueHref(owner, repo, l.issue_number)} className="font-medium hover:underline">
                  {issueKeyOf(l.issue_number)} {l.title}
                </Link>
                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${st.tone}`}>
                  {st.icon}{l.state === 'waiting_on_people' && l.waiting_on ? `Waiting on ${l.waiting_on}` : st.label}
                </span>
                <span className="ml-auto inline-flex items-center gap-2 text-[12px] text-muted-foreground">
                  {l.owner && (
                    <span className="inline-flex items-center gap-1" title="Owner of this subtask">
                      <User className="h-3.5 w-3.5" />{l.owner.username}
                    </span>
                  )}
                  {l.agent && !(l.owner && l.agent.username === l.owner.username) && (
                    <span className="inline-flex items-center gap-1" title={l.claimed ? 'Claimed by' : 'Routed to'}>
                      {l.agent.type === 'agent' ? <Bot className="h-3.5 w-3.5" /> : <User className="h-3.5 w-3.5" />}{l.agent.username}
                    </span>
                  )}
                  {!l.owner && !l.agent && 'no one yet'}
                  {targets && !['closed', 'dev_done'].includes(l.state) && (
                    <HandTo owner={owner} repo={repo} issueNumber={l.issue_number} targets={targets}
                      current={{ agent: l.agent?.type === 'agent' ? l.agent.username : null,
                                 person: l.owner?.username ?? (l.agent?.type === 'human' ? l.agent.username : null) }}
                      onChanged={() => { load(); onChanged?.(); }} placeholder={l.agent ? 'Hand to…' : 'Hand to…'} />
                  )}
                </span>
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground">
                {l.current_step && l.plan && (
                  <span>step {l.current_step.position}/{l.plan.total}: <span className="text-foreground">{l.current_step.title}</span></span>
                )}
                {l.latest && (
                  <span className="min-w-0 truncate">
                    “{l.latest.summary}”{l.latest.percent != null ? ` · ${l.latest.percent}%` : ''} · {ago(l.latest.at)}
                  </span>
                )}
                {!l.latest && l.state !== 'unclaimed' && l.state !== 'assigned' && <span>no progress posted yet</span>}
                {l.questions_waiting_on_people > 0 && (
                  <span className="text-amber-700 dark:text-amber-400">{l.questions_waiting_on_people} question{l.questions_waiting_on_people === 1 ? '' : 's'} for {l.waiting_on ?? l.owner?.username ?? 'a person'}</span>
                )}
                {l.questions_for_agent > 0 && <span>{l.questions_for_agent} for the agent</span>}
                {l.prs.map((p) => (
                  <a key={p.number} href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 hover:underline">
                    <GitPullRequest className="h-3 w-3" />#{p.number} {p.state}
                  </a>
                ))}
                {l.stale_outputs > 0 && <span className="text-amber-700 dark:text-amber-400">built from an older input</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
