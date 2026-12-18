'use client';

/**
 * "Hand to…" — one control for who gets an issue. Pick an agent: it's routed (reserved for it).
 * Pick a person: they become the accountable person and any agent routing is cleared.
 * Used on the Who panel, on each Team lane and on each per-subtask ledger line.
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Loader2 } from 'lucide-react';
import { useIssueKey } from '@/lib/issue-key';

export interface HandoffTargets {
  people: { id: string; username: string }[];
  agents: { username: string; display_name: string; role: string | null }[];
}

export function HandTo({ owner, repo, issueNumber, targets, current, onChanged, className, placeholder }: {
  owner: string; repo: string; issueNumber: number;
  targets: HandoffTargets;
  current?: { person?: string | null; agent?: string | null };
  onChanged: () => void;
  className?: string;
  placeholder?: string;
}) {
  const issueKeyOf = useIssueKey();
  const [busy, setBusy] = useState(false);
  const value = current?.agent ? `agent:${current.agent}` : current?.person ? `person:${current.person}` : '';
  const change = async (v: string) => {
    const username = v ? v.split(':', 2)[1] : null;
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/next/hand-to`, { method: 'POST', body: JSON.stringify({ username }) });
      toast.success(username ? `${issueKeyOf(issueNumber)} handed to ${username}` : `${issueKeyOf(issueNumber)} un-routed`);
      onChanged();
    } catch (e: any) { toast.error(e?.message || 'Could not hand this over'); } finally { setBusy(false); }
  };
  return (
    <span className={`inline-flex items-center gap-1 ${className ?? ''}`}>
      <select value={value} disabled={busy} onChange={(e) => change(e.target.value)}
        className="h-7 max-w-[13rem] rounded-md border border-input bg-background px-2 text-xs" aria-label="Hand to">
        <option value="">{placeholder ?? 'Hand to…'}</option>
        {targets.agents.length > 0 && (
          <optgroup label="Agents">
            {targets.agents.map((a) => <option key={a.username} value={`agent:${a.username}`}>{a.display_name}{a.role ? ` · ${a.role}` : ''}</option>)}
          </optgroup>
        )}
        {targets.people.length > 0 && (
          <optgroup label="People">
            {targets.people.map((p) => <option key={p.username} value={`person:${p.username}`}>{p.username}</option>)}
          </optgroup>
        )}
      </select>
      {busy && <Loader2 className="h-3 w-3 animate-spin text-muted-foreground" />}
    </span>
  );
}
