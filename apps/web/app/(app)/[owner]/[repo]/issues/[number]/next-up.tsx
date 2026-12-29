'use client';

/**
 * Next up — the issue's to-do ledger, "you first". Every line is tagged with its owner (you / a
 * named person / an agent / nobody yet) and carries only the actions that owner can take. The lines
 * and their order come from GET /issues/{n}/next; this component just renders and wires actions.
 */

import { useState, type ReactNode } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { AlertTriangle, Bell, Bot, CheckCircle2, CircleDot, Clock, FastForward, FileText, Hand, HelpCircle, Loader2, MessageSquare, Pause, Play, Repeat, Undo2, Unlock, User, Users } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { formatDateTime } from '@/lib/format-date';
import { ago, type LedgerAction, type LedgerItem, type NextView, type Owner } from './types';
import { HandTo } from './hand-to';
import { issueHref } from '@/lib/issue-key';

function OwnerTag({ owner }: { owner: Owner }) {
  if (owner.kind === 'you') {
    return <span className="inline-flex h-6 shrink-0 items-center rounded-md bg-amber-400 px-2 text-[11px] font-bold uppercase tracking-wide text-amber-950">You</span>;
  }
  if (owner.kind === 'person') {
    return <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md bg-muted px-2 text-[11px] font-semibold text-foreground"><User className="h-3 w-3" />{owner.username}</span>;
  }
  if (owner.kind === 'agent') {
    return <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-md bg-indigo-100 px-2 text-[11px] font-semibold text-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"><Bot className="h-3 w-3" />{owner.username}</span>;
  }
  return <span className="inline-flex h-6 shrink-0 items-center rounded-md border border-dashed px-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Nobody yet</span>;
}

const KIND_ICON: Record<string, JSX.Element> = {
  answer: <HelpCircle className="h-4 w-4 text-amber-600" />,
  review: <CheckCircle2 className="h-4 w-4 text-emerald-600" />,
  blocked: <Pause className="h-4 w-4 text-red-600" />,
  stuck: <AlertTriangle className="h-4 w-4 text-red-600" />,
  spec: <FileText className="h-4 w-4 text-amber-600" />,
  spec_change: <FileText className="h-4 w-4 text-amber-600" />,
  blocked_by: <Pause className="h-4 w-4 text-muted-foreground" />,
  owes_answer: <HelpCircle className="h-4 w-4 text-indigo-600" />,
  building: <CircleDot className="h-4 w-4 text-indigo-600" />,
  routed: <Clock className="h-4 w-4 text-indigo-600" />,
  ready: <Clock className="h-4 w-4 text-muted-foreground" />,
  team: <Users className="h-4 w-4 text-indigo-600" />,
  done: <CheckCircle2 className="h-4 w-4 text-emerald-600" />,
};

// An icon per action, so the buttons scan at a glance.
const ACTION_ICON: Partial<Record<LedgerAction['key'], JSX.Element>> = {
  pick_up: <Hand aria-hidden className="mr-1 h-3.5 w-3.5" />,
  route: <Bot aria-hidden className="mr-1 h-3.5 w-3.5" />,
  close: <CheckCircle2 aria-hidden className="mr-1 h-3.5 w-3.5" />,
  nudge: <Bell aria-hidden className="mr-1 h-3.5 w-3.5" />,
  release: <Unlock aria-hidden className="mr-1 h-3.5 w-3.5" />,
  ask_agent: <MessageSquare aria-hidden className="mr-1 h-3.5 w-3.5" />,
  send_back: <Undo2 aria-hidden className="mr-1 h-3.5 w-3.5" />,
  unblock: <Play aria-hidden className="mr-1 h-3.5 w-3.5" />,
  start_round: <Repeat aria-hidden className="mr-1 h-3.5 w-3.5" />,
  keep_going: <FastForward aria-hidden className="mr-1 h-3.5 w-3.5" />,
};

export function NextUp({ owner, repo, next, onChanged, extra, actionsExtra, bare }: {
  owner: string; repo: string; next: NextView; onChanged: () => void;
  // Page-level controls that belong with the ledger, shown at the header's right end.
  extra?: ReactNode;
  // Controls shown with the first line's actions (e.g. "Split into subtasks"), so they sit beside Pick up / Route.
  actionsExtra?: ReactNode;
  // Render without its own card border (when it sits inside another card).
  bare?: boolean;
}) {
  const base = `/repos/${owner}/${repo}/issues/${next.issue_number}`;
  const [busy, setBusy] = useState<string | null>(null);
  const [text, setText] = useState<Record<string, string>>({});
  const [routing, setRouting] = useState(false);
  const [routeTo, setRouteTo] = useState('');

  const run = async (key: string, fn: () => Promise<unknown>, ok?: string) => {
    setBusy(key);
    try {
      await fn();
      if (ok) toast.success(ok);
      onChanged();
    } catch (e: any) {
      toast.error(e?.message || 'That didn’t work');
      // A 409 means someone else moved first: redraw so the line is gone (or says what it says now), rather than
      // leaving a button that can't work (step 6).
      if (e?.status === 409) onChanged();
    } finally { setBusy(null); }
  };

  const act = (item: LedgerItem, a: LedgerAction) => {
    const k = `${item.kind}:${a.key}`;
    switch (a.key) {
      case 'pick_up':
        return run(k, () => apiFetch(`${base}/lock`, { method: 'POST', body: JSON.stringify({}) }), 'You picked this up');
      case 'release':
        return run(k, () => apiFetch(`${base}/unlock`, { method: 'POST', body: JSON.stringify({ force: true }) }), 'Claim released');
      case 'nudge':
        return run(k, () => apiFetch(`${base}/next/nudge`, { method: 'POST' }), 'Asked the agent for a status update');
      case 'unblock':
        return run(k, () => apiFetch(`${base}/next/unblock`, { method: 'POST' }), 'Unblocked');
      case 'close':
        return run(k, () => apiFetch(base, { method: 'PATCH', body: JSON.stringify({ state: 'closed' }) }), 'Closed');
      case 'send_back': {
        const reason = window.prompt('What needs to change before this is done?');
        if (!reason?.trim()) return;
        return run(k, () => apiFetch(`${base}/next/send-back`, { method: 'POST', body: JSON.stringify({ reason: reason.trim() }) }), 'Sent back to the agent');
      }
      case 'ask_agent': {
        const q = window.prompt('Ask the agent');
        if (!q?.trim()) return;
        return run(k, () => apiFetch(`${base}/questions`, { method: 'POST', body: JSON.stringify({ question: q.trim(), to: 'agent' }) }), 'Asked');
      }
      case 'hand_on':
        // A person finished their phase of the round: pass it on to the next phase's owner (rounds, step 2).
        return run(k, () => apiFetch(`/repos/${owner}/${repo}/agent/hand-off?issue_number=${next.issue_number}`, { method: 'POST', body: JSON.stringify({}) }), 'Handed on');
      case 'continue_round':
        // A check failed past the round limit: the person starts the next round (step 3).
        return run(k, () => apiFetch(`${base}/rounds/continue`, { method: 'POST' }), 'Started the next round');
      case 'start_round':
        // A linked spec moved on while this round is open: replace the round and start the next (step 5).
        return run(k, () => apiFetch(`${base}/rounds/spec-change`, { method: 'POST', body: JSON.stringify({ action: 'start_round' }) }), 'Started the next round');
      case 'keep_going':
        // …or carry on with the new version of the spec, same round.
        return run(k, () => apiFetch(`${base}/rounds/spec-change`, { method: 'POST', body: JSON.stringify({ action: 'keep_going' }) }), 'Kept going on the new spec');
      case 'route':
        setRouting(true);
        return;
      default:
        return;
    }
  };

  const answer = (item: LedgerItem, a: LedgerAction, body: { choice?: string; text?: string }) =>
    run(`answer:${a.question_id}`, () => apiFetch(`${base}/questions/${a.question_id}/answer`, { method: 'POST', body: JSON.stringify(body) }), 'Answered');

  const route = () => run('route', () => apiFetch(`${base}/next/route`, { method: 'POST', body: JSON.stringify({ agent: routeTo || null }) }),
    routeTo ? `Routed to ${routeTo}` : 'Un-routed').then(() => { setRouting(false); setRouteTo(''); });

  return (
    <section aria-label="Next up" className={bare ? '' : 'overflow-hidden rounded-xl border bg-card'}>
      <div className="flex items-center gap-2 px-4 py-2">
        <span className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Next up</span>
        <span className="text-[12px] text-muted-foreground">· who’s on the hook, and for what</span>
        {extra && <span className="ml-auto">{extra}</span>}
      </div>
      {next.ledger.length === 0 && (
        <div className="flex flex-wrap items-center gap-2 border-t px-4 py-3 text-[13px] text-muted-foreground">
          <span>Nothing is waiting on anyone.</span>
          {actionsExtra && <span className="ml-auto">{actionsExtra}</span>}
        </div>
      )}
      <ul className="divide-y border-t">
        {next.ledger.map((item, idx) => {
          const mine = item.owner.kind === 'you';
          return (
            <li key={`${item.kind}-${idx}`} className={`px-4 py-3 ${mine ? 'bg-amber-50/60 dark:bg-amber-950/20' : ''}`}>
              <div className="flex items-start gap-3">
                {item.kind === 'done'
                  ? <span className="inline-flex h-6 shrink-0 items-center rounded-md bg-emerald-50 px-2 text-[11px] font-semibold uppercase tracking-wide text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">Done</span>
                  : <OwnerTag owner={item.owner} />}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    {KIND_ICON[item.kind] ?? <CircleDot className="h-4 w-4 text-muted-foreground" />}
                    <p className="text-[14px] font-medium leading-tight">{item.title}</p>
                    {item.updated_at && <span className="ml-auto shrink-0 text-[11px] text-muted-foreground">{ago(item.updated_at)}</span>}
                  </div>
                  {item.detail && (
                    <p className="mt-0.5 text-[13px] text-muted-foreground">
                      {/* Some lines carry a bare timestamp (e.g. when it was closed) — show it as a date. */}
                      {/^\d{4}-\d{2}-\d{2}T/.test(item.detail) ? `On ${formatDateTime(item.detail)}` : item.detail}
                    </p>
                  )}
                  {item.percent != null && (
                    <div className="mt-1.5 h-1.5 w-48 overflow-hidden rounded-full bg-muted">
                      <div className="h-full rounded-full bg-emerald-500" style={{ width: `${item.percent}%` }} />
                    </div>
                  )}

                  {/* actions */}
                  {(item.actions.length > 0 || (idx === 0 && actionsExtra)) && (
                    <div className="mt-2 flex flex-wrap items-center gap-1.5">
                      {item.actions.map((a) => {
                        const k = `${item.kind}:${a.key}`;
                        if (a.key === 'answer') {
                          const id = a.question_id!;
                          return (
                            <div key={k} className="flex w-full flex-wrap items-center gap-1.5">
                              {(a.options ?? []).map((o) => (
                                <Button key={o} size="sm" className="h-7 px-2.5 text-xs" disabled={busy === `answer:${id}`} onClick={() => answer(item, a, { choice: o })}>{o}</Button>
                              ))}
                              {a.allow_other !== false && (
                                <form className="flex min-w-[14rem] flex-1 items-center gap-1" onSubmit={(e) => { e.preventDefault(); if (text[id]?.trim()) answer(item, a, { text: text[id].trim() }); }}>
                                  <input value={text[id] ?? ''} onChange={(e) => setText({ ...text, [id]: e.target.value })} placeholder="Or write your own answer…"
                                    className="h-7 flex-1 rounded-md border border-input bg-background px-2 text-xs" />
                                  <Button type="submit" size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={!text[id]?.trim() || busy === `answer:${id}`}>Answer</Button>
                                </form>
                              )}
                            </div>
                          );
                        }
                        if (a.key === 'open_spec') {
                          return (a.documents ?? []).map((d) => (
                            <Link key={d.id} href={`/${owner}/${repo}/docs/${d.id}`} className="inline-flex h-7 items-center gap-1 rounded-md border px-2.5 text-xs hover:bg-muted">
                              <FileText className="h-3 w-3" /> Open {d.title}
                            </Link>
                          ));
                        }
                        if (a.key === 'open_issue') {
                          return (
                            <span key={k + a.number} className="inline-flex items-center gap-1.5">
                              <Link href={issueHref(owner, repo, a.number ?? '')} className="inline-flex h-7 items-center rounded-md border px-2.5 text-xs hover:bg-muted">Open #{a.number}</Link>
                              {item.kind.startsWith('child_') && (
                                <HandTo owner={owner} repo={repo} issueNumber={a.number!} onChanged={onChanged}
                                  targets={{ people: next.people.people, agents: next.people.routable_agents }}
                                  current={{ agent: item.owner.kind === 'agent' ? item.owner.username : null }} />
                              )}
                            </span>
                          );
                        }
                        const primary = a.key === 'close' || a.key === 'pick_up' || a.key === 'continue_round' || a.key === 'start_round';
                        return (
                          <Button key={k} size="sm" variant={primary ? 'default' : 'outline'} className="h-7 px-2.5 text-xs"
                            disabled={busy === k || a.enabled === false} title={a.enabled === false ? 'The definition of done isn’t met yet' : undefined}
                            onClick={() => act(item, a)}>
                            {busy === k ? <Loader2 aria-hidden className="mr-1 h-3 w-3 animate-spin" /> : ACTION_ICON[a.key]}{a.label ?? a.key}
                          </Button>
                        );
                      })}
                      {idx === 0 && actionsExtra}
                      {routing && item.actions.some((a) => a.key === 'route') && (
                        <div className="flex w-full items-center gap-1.5 pt-1">
                          <select value={routeTo} onChange={(e) => setRouteTo(e.target.value)} aria-label="Agent to route to" className="h-7 rounded-md border bg-background px-2 text-xs">
                            <option value="">— choose an agent —</option>
                            {next.people.routable_agents.map((a) => <option key={a.username} value={a.username}>{a.display_name} · {a.role ?? 'agent'}</option>)}
                          </select>
                          <Button size="sm" className="h-7 px-2.5 text-xs" disabled={!routeTo || busy === 'route'} onClick={route}>Route</Button>
                          <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" onClick={() => setRouting(false)}>Cancel</Button>
                          {next.people.routable_agents.length === 0 && <span className="text-xs text-muted-foreground">No agents in this workspace yet — mint one under Settings › Agents.</span>}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
