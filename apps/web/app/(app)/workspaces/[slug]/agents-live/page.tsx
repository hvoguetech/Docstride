'use client';

/**
 * Agents live (docs/agent-readiness-plan.md, M6) — the one screen to watch every agent in the
 * workspace: what needs you first (questions agents asked you — answer inline), then each agent and
 * what it's on, work handed off for review, and what shipped in the last day. Refreshes every 15 s.
 * By track (docs/agent-loop-plan.md §2.3): open issues per track, a child track's counted under its parent.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { AlertTriangle, Bot, CheckCircle2, CircleDot, CornerDownRight, GitPullRequest, HelpCircle, KeyRound, Loader2, Pause, Radio, Route } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { issueHref as issuePageOf, useIssueLinkUpdates } from '@/lib/issue-key';

interface IssueRef { owner: string | null; repo: string | null; number: number; title: string }
interface Agent {
  username: string;
  state: 'working' | 'waiting_on_people' | 'blocked' | 'stuck' | 'idle';
  working_on: IssueRef | null;
  other_claims: IssueRef[];
  current_step: { title: string; position: number } | null;
  plan: { total: number; done: number } | null;
  latest: { summary: string; percent?: number | null; at?: string | null } | null;
  questions_waiting: number;
  prs: { number: number; url: string; state: string }[];
  key_expires_in_days: number | null;
}
interface Question {
  id: string; question: string; options: string[]; allow_other: boolean;
  asked_by: { username: string } | null; asked_at: string | null; issue: IssueRef;
}
interface Live {
  agents: Agent[];
  waiting_on_you: Question[];
  waiting_on_others: number;
  ready_for_review: (IssueRef & { updated_at: string | null; prs: { number: number; url: string; state: string }[] })[];
  shipped: { kind: string; ref: string | null; url: string | null; by: { username: string } | null; at: string | null; issue: IssueRef; stale: boolean; stale_inputs: string[] }[];
  summary: Record<string, number>;
  /** Open issues per track; a parent's counts include the tracks that extend it. */
  by_track?: TrackRow[];
}
interface TrackCounts { open: number; in_round: number; waiting_on_people: number; open_blockers: number }
interface TrackRow extends TrackCounts { track: { id: string; label: string }; children: (TrackCounts & { track: { id: string; label: string } })[] }

const STATE: Record<Agent['state'], { label: string; tone: string; icon: JSX.Element }> = {
  waiting_on_people: { label: 'Waiting on you', tone: 'text-amber-800 bg-amber-50 dark:bg-amber-950/40 dark:text-amber-300', icon: <HelpCircle className="h-3 w-3" /> },
  stuck: { label: 'No update 30m+', tone: 'text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300', icon: <AlertTriangle className="h-3 w-3" /> },
  blocked: { label: 'Blocked', tone: 'text-red-700 bg-red-50 dark:bg-red-950/40 dark:text-red-300', icon: <Pause className="h-3 w-3" /> },
  working: { label: 'Working', tone: 'text-indigo-700 bg-indigo-50 dark:bg-indigo-950/40 dark:text-indigo-300', icon: <CircleDot className="h-3 w-3" /> },
  idle: { label: 'Idle', tone: 'text-muted-foreground bg-muted', icon: <Pause className="h-3 w-3" /> },
};

function ago(iso?: string | null) {
  if (!iso) return '';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

const issueHref = (i: IssueRef) => (i.owner && i.repo ? issuePageOf(i.owner, i.repo, i.number) : '#');

export default function AgentsLivePage() {
  useIssueLinkUpdates();   // links switch to /issue/DP-9 once the project's ID has loaded
  const { slug } = useParams<{ slug: string }>();
  const [live, setLive] = useState<Live | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [other, setOther] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    if (!slug) return;
    try { setLive(await apiFetch<Live>(`/workspaces/${slug}/agent-changes/live`)); } catch { /* keep last */ }
  }, [slug]);
  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  const answer = async (q: Question, body: { choice?: string; text?: string }) => {
    if (!q.issue.owner || !q.issue.repo) return;
    setBusy(q.id);
    try {
      await apiFetch(`/repos/${q.issue.owner}/${q.issue.repo}/issues/${q.issue.number}/questions/${q.id}/answer`, {
        method: 'POST', body: JSON.stringify(body),
      });
      toast.success(`Answered ${q.asked_by?.username ?? 'the agent'}`);
      await load();
    } catch (e: any) { toast.error(e?.message || 'Could not answer'); } finally { setBusy(null); }
  };

  if (!live) {
    return <div className="flex items-center gap-2 p-8 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading agents…</div>;
  }
  const s = live.summary;

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="flex items-center gap-2 t-h1"><Radio className="h-6 w-6 text-indigo-600" /> Agents live</h1>
          <p className="mt-1 text-sm text-muted-foreground">Every agent working in this workspace, and what needs you. Updates every 15 seconds.</p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          {[
            [plural(s.agents ?? 0, 'agent'), ''],
            [`${s.working ?? 0} working`, ''],
            [`${plural(s.questions_for_you ?? 0, 'question')} for you`, s.questions_for_you ? 'border-amber-300 text-amber-800 dark:text-amber-300' : ''],
            [`${s.stuck ?? 0} stuck`, s.stuck ? 'border-red-300 text-red-700 dark:text-red-300' : ''],
            [`${s.ready_for_review ?? 0} to review`, ''],
            [`${s.shipped_today ?? 0} shipped today`, ''],
          ].map(([t, tone]) => (
            <span key={t} className={`rounded-full border px-2.5 py-1 ${tone}`}>{t}</span>
          ))}
        </div>
      </div>

      {/* Needs you first */}
      {live.waiting_on_you.length > 0 && (
        <section className="space-y-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold"><HelpCircle className="h-4 w-4 text-amber-600" /> Waiting on you</h2>
          <div className="grid gap-2 md:grid-cols-2">
            {live.waiting_on_you.map((q) => (
              <div key={q.id} className="rounded-lg border border-amber-300 bg-amber-50/60 p-3 dark:border-amber-800 dark:bg-amber-950/30">
                <p className="text-xs text-muted-foreground">
                  <Bot className="mr-1 inline h-3 w-3" />{q.asked_by?.username ?? 'agent'} · <Link href={issueHref(q.issue)} className="hover:underline">{q.issue.repo} #{q.issue.number}</Link> · {ago(q.asked_at)}
                </p>
                <p className="mt-1 text-sm font-medium">{q.question}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  {q.options.map((o) => (
                    <Button key={o} size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={busy === q.id} onClick={() => answer(q, { choice: o })}>{o}</Button>
                  ))}
                  {q.allow_other && (
                    <form className="flex min-w-[12rem] flex-1 items-center gap-1" onSubmit={(e) => { e.preventDefault(); if (other[q.id]?.trim()) answer(q, { text: other[q.id].trim() }); }}>
                      <input value={other[q.id] ?? ''} onChange={(e) => setOther({ ...other, [q.id]: e.target.value })} placeholder="Or write an answer…"
                        className="h-7 flex-1 rounded border border-input bg-background px-2 text-xs" />
                    </form>
                  )}
                </div>
              </div>
            ))}
          </div>
          {live.waiting_on_others > 0 && <p className="text-xs text-muted-foreground">{live.waiting_on_others} more waiting on other people.</p>}
        </section>
      )}

      {/* Agents */}
      <section className="space-y-2">
        <h2 className="flex items-center gap-1.5 text-sm font-semibold"><Bot className="h-4 w-4 text-indigo-600" /> Agents</h2>
        {live.agents.length === 0 ? (
          <p className="rounded-lg border p-6 text-center text-sm text-muted-foreground">No agent has claimed work or reported in the last day.</p>
        ) : (
          <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {live.agents.map((a) => {
              const st = STATE[a.state];
              const pct = a.latest?.percent ?? (a.plan && a.plan.total ? Math.round((a.plan.done / a.plan.total) * 100) : null);
              return (
                <div key={a.username} className="rounded-lg border bg-card p-3">
                  <div className="flex items-center gap-2">
                    <Bot className="h-4 w-4 text-indigo-600" />
                    <span className="text-sm font-medium">{a.username}</span>
                    <span className={`ml-auto inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${st.tone}`}>{st.icon}{st.label}</span>
                  </div>
                  {a.working_on ? (
                    <Link href={issueHref(a.working_on)} className="mt-1.5 block truncate text-[13px] hover:underline">
                      {a.working_on.repo} #{a.working_on.number} · {a.working_on.title}
                    </Link>
                  ) : <p className="mt-1.5 text-[13px] text-muted-foreground">Not on an issue right now</p>}
                  {a.current_step && a.plan && (
                    <p className="mt-1 text-xs text-muted-foreground">step {a.current_step.position}/{a.plan.total}: <span className="text-foreground">{a.current_step.title}</span></p>
                  )}
                  {pct != null && (
                    <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted">
                      <div className="h-full rounded-full bg-emerald-500 transition-all" style={{ width: `${pct}%` }} />
                    </div>
                  )}
                  {a.latest && <p className="mt-1.5 line-clamp-2 text-xs text-muted-foreground">“{a.latest.summary}” · {ago(a.latest.at)}</p>}
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
                    {a.prs.map((p) => (
                      <a key={p.number} href={p.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-0.5 hover:underline"><GitPullRequest className="h-3 w-3" />#{p.number}</a>
                    ))}
                    {a.other_claims.length > 0 && <span>+{a.other_claims.length} more claimed</span>}
                    {a.key_expires_in_days != null && a.key_expires_in_days <= 7 && (
                      <span className="inline-flex items-center gap-0.5 text-amber-700 dark:text-amber-400"><KeyRound className="h-3 w-3" />key expires in {a.key_expires_in_days}d</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Handed off for review */}
        <section className="space-y-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold"><CheckCircle2 className="h-4 w-4 text-emerald-600" /> Ready for your review</h2>
          {live.ready_for_review.length === 0 ? (
            <p className="text-xs text-muted-foreground">Nothing handed off right now.</p>
          ) : (
            <ul className="divide-y rounded-lg border">
              {live.ready_for_review.map((r) => (
                <li key={`${r.repo}-${r.number}`} className="flex items-center gap-2 px-3 py-2 text-[13px]">
                  <Link href={issueHref(r)} className="min-w-0 truncate hover:underline">{r.repo} #{r.number} · {r.title}</Link>
                  <span className="ml-auto flex shrink-0 items-center gap-2 text-xs text-muted-foreground">
                    {r.prs.map((p) => <a key={p.number} href={p.url} target="_blank" rel="noreferrer" className="hover:underline">PR #{p.number}</a>)}
                    {ago(r.updated_at)}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        {/* Shipped */}
        <section className="space-y-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold"><GitPullRequest className="h-4 w-4" /> Shipped in the last day</h2>
          {live.shipped.length === 0 ? (
            <p className="text-xs text-muted-foreground">No PRs, commits or hand-offs yet today.</p>
          ) : (
            <ul className="divide-y rounded-lg border">
              {live.shipped.map((x, i) => (
                <li key={i} className="px-3 py-2 text-[13px]">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{x.kind === 'pr' ? `PR #${x.ref}` : x.kind === 'commit' ? `Commit ${(x.ref || '').slice(0, 8)}` : 'Dev done'}</span>
                    <Link href={issueHref(x.issue)} className="min-w-0 truncate text-muted-foreground hover:underline">{x.issue.repo} #{x.issue.number}</Link>
                    <span className="ml-auto shrink-0 text-xs text-muted-foreground">{x.by?.username} · {ago(x.at)}</span>
                  </div>
                  {x.stale && <p className="mt-0.5 text-xs text-amber-700 dark:text-amber-400">Built from an older input: {x.stale_inputs.join(' · ')}</p>}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      {/* By track — children counted under their parent */}
      {(live.by_track?.length ?? 0) > 0 && (
        <section aria-labelledby="by-track" className="space-y-2">
          <h2 id="by-track" className="flex items-center gap-1.5 text-sm font-semibold">
            <Route aria-hidden className="h-4 w-4 text-sky-600" /> By track
            <span className="font-normal text-foreground/70">· open issues; a track’s count includes the tracks that extend it</span>
          </h2>
          <div className="overflow-x-auto rounded-lg border bg-card">
            <table className="w-full text-[13px] tabular-nums">
              <thead>
                <tr className="border-b text-[11px] uppercase tracking-wide text-muted-foreground">
                  <th scope="col" className="px-3 py-2 text-left font-semibold">Track</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Open</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">In a round</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Waiting on people</th>
                  <th scope="col" className="px-3 py-2 text-right font-semibold">Open blockers</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {live.by_track!.flatMap((r) => [
                  <tr key={r.track.id}>
                    <th scope="row" className="px-3 py-2 text-left font-semibold">{r.track.label}</th>
                    <td className="px-3 py-2 text-right">{r.open}</td>
                    <td className="px-3 py-2 text-right">{r.in_round}</td>
                    <td className="px-3 py-2 text-right">{r.waiting_on_people}</td>
                    <td className={`px-3 py-2 text-right ${r.open_blockers ? 'font-semibold text-red-700 dark:text-red-400' : ''}`}>{r.open_blockers}</td>
                  </tr>,
                  ...r.children.map((c) => (
                    <tr key={c.track.id} className="text-muted-foreground">
                      <th scope="row" className="px-3 py-2 pl-6 text-left font-normal text-foreground/85">
                        <span className="inline-flex items-center gap-1.5"><CornerDownRight aria-hidden className="h-3.5 w-3.5" />{c.track.label}<span className="sr-only"> (extends {r.track.label})</span></span>
                      </th>
                      <td className="px-3 py-2 text-right">{c.open}</td>
                      <td className="px-3 py-2 text-right">{c.in_round}</td>
                      <td className="px-3 py-2 text-right">{c.waiting_on_people}</td>
                      <td className={`px-3 py-2 text-right ${c.open_blockers ? 'font-semibold text-red-700 dark:text-red-400' : ''}`}>{c.open_blockers}</td>
                    </tr>
                  )),
                ])}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
