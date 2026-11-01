'use client';

/**
 * Who — people and agents kept apart. The accountable person answers, reviews the hand-off and
 * closes; the agent is routed (reserved for it) and then claims. Changing either is one select.
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Bot, KeyRound, Loader2, User } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { ago, type Issue, type NextView } from './types';

interface Member { id: string; username: string; avatar_url?: string | null; user_type?: string | null }

export function WhoPanel({ owner, repo, issue, next, members, onChanged }: {
  owner: string; repo: string; issue: Issue; next: NextView; members: Member[]; onChanged: () => void;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issue.number}`;
  const [busy, setBusy] = useState(false);
  const [pickPerson, setPickPerson] = useState(false);
  const [pickAgent, setPickAgent] = useState(false);
  const people = members.filter((m) => m.user_type !== 'agent');
  const agentIds = new Set(issue.assignees.filter((a) => next.people.agent && a.username === next.people.agent.username).map((a) => a.id));

  const setPerson = async (userId: string) => {
    setBusy(true);
    try {
      await apiFetch(base, { method: 'PATCH', body: JSON.stringify({ assignee_ids: [userId, ...agentIds] }) });
      toast.success('Accountable person updated');
      setPickPerson(false);
      onChanged();
    } catch (e: any) { toast.error(e?.message || 'Could not update'); } finally { setBusy(false); }
  };
  const route = async (agent: string | null) => {
    setBusy(true);
    try {
      await apiFetch(`${base}/next/route`, { method: 'POST', body: JSON.stringify({ agent }) });
      toast.success(agent ? `Routed to ${agent}` : 'Un-routed');
      setPickAgent(false);
      onChanged();
    } catch (e: any) { toast.error(e?.message || 'Could not route'); } finally { setBusy(false); }
  };
  const release = async () => {
    setBusy(true);
    try { await apiFetch(`${base}/unlock`, { method: 'POST', body: JSON.stringify({}) }); toast.success('Claim released'); onChanged(); }
    catch (e: any) { toast.error(e?.message || 'Could not release'); } finally { setBusy(false); }
  };

  const acc = next.people.accountable;
  const ag = next.people.agent;
  const holder = next.people.holder;

  return (
    <section className="space-y-4 rounded-xl border bg-card p-4">
      <div>
        <div className="flex items-center justify-between">
          <h3 className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Accountable</h3>
          <button type="button" className="text-[11px] text-muted-foreground underline hover:text-foreground" onClick={() => setPickPerson(!pickPerson)}>change</button>
        </div>
        {acc ? (
          <div className="mt-1.5 flex items-center gap-2 text-[13px]">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-muted text-[12px] font-semibold">{acc.username.charAt(0).toUpperCase()}</span>
            <span className="font-medium">{acc.username}</span>
          </div>
        ) : <p className="mt-1.5 text-[13px] text-muted-foreground">No one</p>}
        <p className="mt-1 text-[11px] text-muted-foreground">Answers the agent, reviews the hand-off, closes.</p>
        {pickPerson && (
          <select className="mt-2 h-8 w-full rounded-md border bg-background px-2 text-xs" disabled={busy} defaultValue=""
            onChange={(e) => e.target.value && setPerson(e.target.value)}>
            <option value="">— choose a person —</option>
            {people.map((m) => <option key={m.id} value={m.id}>{m.username}</option>)}
          </select>
        )}
      </div>

      <div className="border-t pt-3">
        <div className="flex items-center justify-between">
          <h3 className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Agent</h3>
          <button type="button" className="text-[11px] text-muted-foreground underline hover:text-foreground" onClick={() => setPickAgent(!pickAgent)}>
            {ag ? 'change' : 'route'}
          </button>
        </div>
        {ag ? (
          <div className="mt-1.5 text-[13px]">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-full bg-indigo-100 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300"><Bot className="h-4 w-4" /></span>
              <span className="font-medium">{ag.username}</span>
            </div>
            <p className="mt-1 text-[11px] text-muted-foreground">
              {ag.claimed ? `Claimed ${ago(ag.claimed_at)} · working` : 'Routed · waiting for it to claim'}
              {ag.key_expires_in_days != null && ag.key_expires_in_days <= 7 && (
                <span className="ml-1 inline-flex items-center gap-0.5 text-amber-700 dark:text-amber-400"><KeyRound className="h-3 w-3" />key expires in {ag.key_expires_in_days}d</span>
              )}
            </p>
            <div className="mt-2 flex gap-1.5">
              {ag.claimed && <Button size="sm" variant="outline" className="h-7 px-2 text-xs" disabled={busy} onClick={release}>Release claim</Button>}
              {!ag.claimed && <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" disabled={busy} onClick={() => route(null)}>Un-route</Button>}
            </div>
          </div>
        ) : holder ? (
          <div className="mt-1.5 flex items-center gap-2 text-[13px]">
            <User className="h-4 w-4 text-muted-foreground" />
            <span className="font-medium">{holder.username}</span>
            <span className="text-[11px] text-muted-foreground">is working on this (person)</span>
          </div>
        ) : (
          <p className="mt-1.5 text-[13px] text-muted-foreground">No agent on this</p>
        )}
        {pickAgent && (
          <select className="mt-2 h-8 w-full rounded-md border bg-background px-2 text-xs" disabled={busy} defaultValue=""
            onChange={(e) => e.target.value && route(e.target.value)}>
            <option value="">— choose an agent —</option>
            {next.people.routable_agents.map((a) => <option key={a.username} value={a.username}>{a.display_name} · {a.role ?? 'agent'}</option>)}
          </select>
        )}
        {pickAgent && next.people.routable_agents.length === 0 && (
          <p className="mt-1 text-[11px] text-muted-foreground">No agents in this workspace yet — mint one under Settings › Agents.</p>
        )}
        {busy && <Loader2 className="mt-2 h-3.5 w-3.5 animate-spin text-muted-foreground" />}
      </div>
    </section>
  );
}
