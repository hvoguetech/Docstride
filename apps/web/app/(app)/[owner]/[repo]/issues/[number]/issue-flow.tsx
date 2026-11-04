'use client';

/*
 * The issue's flow, folded into the issue page (S1 layout):
 *  - useIssueNext   — GET /issues/{n}/next (stage, ledger, definition of done, people, spec), kept live.
 *  - FlowCard       — the stage rail and the Next-up ledger in one card at the top of the main column,
 *                     with "Split into subtasks" beside the ledger's own actions.
 *  - WhoSection     — the side panel's Who group: the accountable person and the agent, kept apart,
 *                     with one "Hand to…" control.
 *  - SpecReadiness  — the readiness chip for a linked spec document.
 */

import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';
import { ArrowRight, Bot, KeyRound, Loader2, Lock, Route, SlidersHorizontal, Split } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { StageRail } from './stage-rail';
import { NextUp } from './next-up';
import { HandTo, type HandoffTargets } from './hand-to';
import { SideHeading } from './side-section';
import { ago, type NextView, type PhasesView } from './types';
import { ownerLabel, producesLabel } from '@/lib/phases';

/** The issue's /next view, refreshed every 15 s while the tab is visible (agents work in the background). */
export function useIssueNext(owner: string, repo: string, issueNumber: number) {
  const [next, setNext] = useState<NextView | null>(null);
  const url = `/repos/${owner}/${repo}/issues/${issueNumber}/next`;
  const reload = useCallback(() => apiFetch<NextView>(url).then(setNext).catch(() => {}), [url]);
  useEffect(() => {
    setNext(null);
    void reload();
    const t = setInterval(() => {
      if (typeof document === 'undefined' || document.visibilityState === 'visible') void reload();
    }, 15000);
    return () => clearInterval(t);
  }, [reload]);
  return { next, reload };
}

export const handoffTargets = (next: NextView): HandoffTargets => ({ people: next.people.people, agents: next.people.routable_agents });

/** The issue's track and its phases in one line, with "Customize phases" (docs/agent-loop-plan.md, step 1).
 * Until rounds exist (step 2) the stage rail below stays the one that moves. */
export function PhasesLine({ phases, onCustomize }: { phases: PhasesView; onCustomize?: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-b px-4 py-2">
      {phases.track && <TrackChip label={phases.track.label} />}
      <ol aria-label="Phases" className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[13px]">
        {phases.steps.map((p, i) => (
          <li key={p.key} className="inline-flex items-center gap-1.5">
            {i > 0 && <ArrowRight aria-hidden className="h-3 w-3 text-muted-foreground" />}
            <span className="font-medium" title={`${p.label} · ${ownerLabel(p.owner)}${p.produces ? ` · ${producesLabel(p.produces)}` : ''}`}>{p.label}</span>
          </li>
        ))}
      </ol>
      {phases.customized && (
        <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950/50 dark:text-amber-300">customized</span>
      )}
      {onCustomize && (
        <button type="button" onClick={onCustomize}
          className="ml-auto inline-flex h-7 items-center gap-1.5 rounded-md px-2 text-[12.5px] font-medium text-foreground/75 outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
          <SlidersHorizontal aria-hidden className="h-3.5 w-3.5" /> Customize phases
        </button>
      )}
    </div>
  );
}

/** A track name as a small chip (under the title, in Properties, in the flow card). */
export function TrackChip({ label }: { label: string }) {
  return (
    <span className="inline-flex h-6 shrink-0 items-center gap-1 rounded-full border border-sky-300 bg-sky-50 px-2 text-[12px] font-semibold text-sky-800 dark:border-sky-800 dark:bg-sky-950/50 dark:text-sky-300">
      <Route aria-hidden className="h-3 w-3" /> {label}
    </span>
  );
}

/** Stage rail + Next up, in one card. */
export function FlowCard({ owner, repo, next, onChanged, onSplit, onCustomize }: {
  owner: string; repo: string; next: NextView; onChanged: () => void;
  /** Opens the Split-into-subtasks dialog; omitted on a closed issue. */
  onSplit?: () => void;
  /** Opens Customize phases; omitted for agents. */
  onCustomize?: () => void;
}) {
  return (
    <section aria-label="Where this issue stands" className="overflow-hidden rounded-xl border bg-card">
      {next.phases && <PhasesLine phases={next.phases} onCustomize={onCustomize} />}
      <div className="px-5 pb-3.5 pt-4">
        <StageRail stage={next.stage} />
      </div>
      <div className="border-t">
        <NextUp
          bare
          owner={owner}
          repo={repo}
          next={next}
          onChanged={onChanged}
          actionsExtra={onSplit && (
            <Button size="sm" variant="outline" className="h-7 gap-1 px-2.5 text-xs" onClick={onSplit}>
              <Split aria-hidden className="h-3.5 w-3.5" /> Split into subtasks
            </Button>
          )}
        />
      </div>
    </section>
  );
}

const whoRow = 'grid grid-cols-[88px_minmax(0,1fr)] items-start gap-2';
const whoLabel = 'pt-[5px] text-[12.5px] text-muted-foreground';
const initials = (name: string) => name.slice(0, 2).toUpperCase();

/** Who — the accountable person (answers, reviews the hand-off, closes) and the agent (routed, then claims). */
export function WhoSection({ owner, repo, issueNumber, next, onChanged }: {
  owner: string; repo: string; issueNumber: number; next: NextView; onChanged: () => void;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;
  const [busy, setBusy] = useState(false);
  const acc = next.people.accountable;
  const ag = next.people.agent;
  const holder = next.people.holder;

  const run = async (fn: () => Promise<unknown>, ok: string, fail: string) => {
    setBusy(true);
    try { await fn(); toast.success(ok); onChanged(); }
    catch (e: any) { toast.error(e?.message || fail); }
    finally { setBusy(false); }
  };
  const unroute = () => run(() => apiFetch(`${base}/next/route`, { method: 'POST', body: JSON.stringify({ agent: null }) }), 'Un-routed', 'Could not un-route');
  const release = () => run(() => apiFetch(`${base}/unlock`, { method: 'POST', body: JSON.stringify({}) }), 'Claim released', 'Could not release');

  return (
    <section aria-labelledby="issue-who">
      <SideHeading
        right={(
          <HandTo owner={owner} repo={repo} issueNumber={issueNumber} onChanged={onChanged}
            targets={handoffTargets(next)} current={{ agent: ag?.username ?? null }} />
        )}
      >
        <span id="issue-who">Who</span>
      </SideHeading>
      <div className="mt-2 space-y-2.5">
        <div className={whoRow}>
          <span className={whoLabel}>Accountable</span>
          <div className="min-w-0 px-0.5 py-1 text-[13px]">
            {acc ? (
              <span className="inline-flex items-center gap-1.5">
                <span aria-hidden className="grid h-[22px] w-[22px] place-items-center rounded-full bg-accent text-[9.5px] font-semibold text-accent-foreground">
                  {initials(acc.username)}
                </span>
                <span className="font-medium">{acc.username}</span>
              </span>
            ) : <span className="text-muted-foreground">No one yet</span>}
            <p className="mt-1 text-[11.5px] leading-4 text-muted-foreground">Answers the agent, reviews the hand-off, closes.</p>
          </div>
        </div>

        <div className={whoRow}>
          <span className={whoLabel}>Agent</span>
          <div className="min-w-0 px-0.5 py-1 text-[13px]">
            {ag ? (
              <>
                <span className="inline-flex items-center gap-1.5">
                  <span aria-hidden className="grid h-[22px] w-[22px] place-items-center rounded-full bg-indigo-100 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300">
                    <Bot className="h-3.5 w-3.5" />
                  </span>
                  <span className="font-medium">{ag.username}</span>
                </span>
                <p className="mt-1 text-[11.5px] leading-4 text-muted-foreground">
                  {ag.claimed ? `Claimed ${ago(ag.claimed_at)} · working` : 'Routed · waiting for it to claim'}
                  {ag.key_expires_in_days != null && ag.key_expires_in_days <= 7 && (
                    <span className="ml-1 inline-flex items-center gap-0.5 text-amber-700 dark:text-amber-400">
                      <KeyRound aria-hidden className="h-3 w-3" />key expires in {ag.key_expires_in_days}d
                    </span>
                  )}
                </p>
                <div className="mt-1.5 flex items-center gap-1.5">
                  {ag.claimed
                    ? <Button size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={busy} onClick={release}>Release claim</Button>
                    : <Button size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={busy} onClick={unroute}>Un-route</Button>}
                  {busy && <Loader2 role="img" aria-label="Working" className="h-3.5 w-3.5 animate-spin text-muted-foreground" />}
                </div>
              </>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-muted-foreground">
                <Bot aria-hidden className="h-3.5 w-3.5" /> None yet
              </span>
            )}
            {!ag && next.people.routable_agents.length === 0 && (
              <p className="mt-1 text-[11.5px] leading-4 text-muted-foreground">No agents in this workspace yet. Add one under Settings › Agents.</p>
            )}
          </div>
        </div>

        {holder && !ag && (
          <div className={whoRow}>
            <span className={whoLabel}>Claimed by</span>
            <div className="min-w-0 px-0.5 py-1 text-[13px]">
              <span className="inline-flex items-center gap-1.5">
                <Lock aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                <span className="font-medium">{holder.username}</span>
                <span className="text-[11.5px] text-muted-foreground">is working on this</span>
              </span>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}

/** Readiness of a linked spec document: approved & locked is what agents build from. */
export function SpecReadiness({ readiness, locked }: { readiness: string; locked: boolean }) {
  const ready = readiness === 'agent_ready';
  const label = ready ? (locked ? 'approved & locked' : 'approved, not locked') : readiness.replace(/_/g, ' ');
  return (
    <span
      title="Spec readiness"
      className={cn(
        'shrink-0 rounded-full px-1.5 py-0.5 text-[10.5px] font-medium',
        ready && locked
          ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
          : 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300',
      )}
    >
      {label}
    </span>
  );
}
