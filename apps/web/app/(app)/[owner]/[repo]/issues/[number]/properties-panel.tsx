'use client';

/**
 * Properties — type, priority, labels, milestone, release. One PATCH per change with the issue's
 * version echoed back (a 409 means someone else changed it; we reload).
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import type { Issue } from './types';

interface Label { id: string; name: string; color: string }
interface Named { id: string; title?: string; name?: string }

const PRIORITIES = ['low', 'normal', 'high', 'critical'];
const TYPES = ['task', 'bug', 'feature', 'epic', 'chore', 'ticket'];

export function PropertiesPanel({ owner, repo, issue, labels, milestones, releases, onChanged }: {
  owner: string; repo: string; issue: Issue; labels: Label[]; milestones: Named[]; releases: Named[]; onChanged: () => void;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issue.number}`;
  const [busy, setBusy] = useState(false);
  const patch = async (body: Record<string, unknown>) => {
    setBusy(true);
    try {
      await apiFetch(base, { method: 'PATCH', body: JSON.stringify({ ...body, expected_version: issue.version }) });
      onChanged();
    } catch (e: any) {
      toast.error((e?.status === 409 ? 'Someone changed this issue meanwhile — reloaded. ' : '') + (e?.message || 'Could not update'));
      onChanged();
    } finally { setBusy(false); }
  };
  const has = new Set(issue.labels.map((l) => l.id));
  const toggleLabel = (id: string) => {
    const next = has.has(id) ? issue.labels.filter((l) => l.id !== id).map((l) => l.id) : [...issue.labels.map((l) => l.id), id];
    return patch({ label_ids: next });
  };
  const sel = 'h-8 w-full rounded-md border bg-background px-2 text-xs';

  return (
    <section className="space-y-3 rounded-xl border bg-card p-4 text-[13px]">
      <h3 className="text-[11px] font-bold uppercase tracking-wider text-muted-foreground">Properties</h3>
      <label className="block">
        <span className="text-[11px] text-muted-foreground">Type</span>
        <select className={sel} value={issue.type} disabled={busy} onChange={(e) => patch({ type: e.target.value })}>
          {TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
      </label>
      <label className="block">
        <span className="text-[11px] text-muted-foreground">Priority</span>
        <select className={sel} value={issue.priority} disabled={busy} onChange={(e) => patch({ priority: e.target.value })}>
          {PRIORITIES.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </label>
      <div>
        <span className="text-[11px] text-muted-foreground">Labels</span>
        <div className="mt-1 flex flex-wrap gap-1">
          {labels.length === 0 && <span className="text-[12px] text-muted-foreground">No labels in this project</span>}
          {labels.map((l) => (
            <button key={l.id} type="button" disabled={busy} onClick={() => toggleLabel(l.id)}
              className={`rounded-full border px-2 py-0.5 text-[11px] ${has.has(l.id) ? 'text-white' : 'text-muted-foreground hover:bg-muted'}`}
              style={has.has(l.id) ? { backgroundColor: `#${l.color.replace('#', '')}`, borderColor: `#${l.color.replace('#', '')}` } : {}}>
              {l.name}
            </button>
          ))}
        </div>
      </div>
      <label className="block">
        <span className="text-[11px] text-muted-foreground">Milestone</span>
        <select className={sel} value={issue.milestone_id ?? ''} disabled={busy} onChange={(e) => patch({ milestone_id: e.target.value || null })}>
          <option value="">None</option>
          {milestones.map((m) => <option key={m.id} value={m.id}>{m.title ?? m.name}</option>)}
        </select>
      </label>
      <label className="block">
        <span className="text-[11px] text-muted-foreground">Release</span>
        <select className={sel} value={issue.release_id ?? ''} disabled={busy} onChange={(e) => patch({ release_id: e.target.value || null })}>
          <option value="">None</option>
          {releases.map((r) => <option key={r.id} value={r.id}>{r.name ?? r.title}</option>)}
        </select>
      </label>
    </section>
  );
}
