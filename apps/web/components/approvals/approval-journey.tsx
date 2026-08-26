'use client';

/**
 * Approval journey (atlas #682) — the complete, attributed, timestamped timeline of a document's
 * approval run(s): started → each stage advanced/asked/rejected (agent + rationale) → question
 * answered (by whom, e.g. Slack) → final human approval. A doc may have several runs (e.g. rejected →
 * restarted); each is its own timeline, newest first. Renders an empty note when there are no runs.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Loader2, GitBranch, Play, Check, MessageSquare, CornerDownRight, Ban, ShieldCheck } from 'lucide-react';
import { APPROVAL_STATUS_LABEL, APPROVAL_STATUS_BADGE } from './status';

interface Result { position: number; action: string | null; verdict: string | null; response: string | null; actor: string | null; stage_name: string | null; created_at: string | null; }
interface Run { id: string; workflow_name: string | null; status: string; results: Result[]; created_at?: string; }

const ACTION: Record<string, { label: string; icon: any; cls: string }> = {
  start: { label: 'Approval started', icon: Play, cls: 'text-blue-600' },
  advance: { label: 'Advanced', icon: Check, cls: 'text-emerald-600' },
  ask: { label: 'Asked a question', icon: MessageSquare, cls: 'text-amber-600' },
  answer: { label: 'Answered', icon: CornerDownRight, cls: 'text-emerald-600' },
  reject: { label: 'Sent back for rework', icon: Ban, cls: 'text-destructive' },
  approve: { label: 'Approved & locked', icon: ShieldCheck, cls: 'text-violet-600' },
};
// Gate-driven verdicts (no action) fall back to these.
const VERDICT: Record<string, { label: string; icon: any; cls: string }> = {
  pass: { label: 'Passed', icon: Check, cls: 'text-emerald-600' },
  fail: { label: 'Failed', icon: MessageSquare, cls: 'text-amber-600' },
  error: { label: 'Gate error', icon: Ban, cls: 'text-destructive' },
};

function fmt(ts: string | null): string {
  if (!ts) return '';
  const d = new Date(ts);
  return isNaN(d.getTime()) ? '' : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function ApprovalJourney({ slug, docId }: { slug: string; docId: string }) {
  const [runs, setRuns] = useState<Run[] | null>(null);

  useEffect(() => {
    if (!slug || !docId) return;
    let alive = true;
    apiFetch<Run[]>(`/workspaces/${slug}/approvals/runs?document_id=${docId}`)
      .then((r) => { if (alive) setRuns(r ?? []); })
      .catch(() => { if (alive) setRuns([]); });
    return () => { alive = false; };
  }, [slug, docId]);

  if (runs === null) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (runs.length === 0) return <p className="py-8 text-sm text-muted-foreground">This document has no approval runs yet. Start one from the Approval workflow control in Governance.</p>;

  return (
    <div className="space-y-5">
      {runs.map((run) => (
        <div key={run.id} className="rounded-lg border p-4">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <GitBranch className="h-4 w-4 text-muted-foreground" />
            <span className="text-sm font-semibold">{run.workflow_name || 'Approval'}</span>
            <span className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${APPROVAL_STATUS_BADGE[run.status] || 'bg-muted text-muted-foreground'}`}>
              {APPROVAL_STATUS_LABEL[run.status] || run.status}
            </span>
          </div>

          <ol className="relative space-y-3 border-l pl-5">
            {run.results.map((r, i) => {
              const meta = (r.action && ACTION[r.action]) || (r.verdict && VERDICT[r.verdict]) || ACTION.start;
              const Icon = meta.icon;
              return (
                <li key={i} className="relative">
                  <span className={`absolute -left-[26px] flex h-5 w-5 items-center justify-center rounded-full bg-background ring-4 ring-background ${meta.cls}`}>
                    <Icon className="h-3.5 w-3.5" />
                  </span>
                  <div className="flex flex-wrap items-baseline gap-x-2 text-sm">
                    <span className="font-medium">{meta.label}</span>
                    {r.stage_name && <span className="text-xs text-muted-foreground">· {r.stage_name}</span>}
                    {r.actor && <span className="text-xs text-muted-foreground">· {r.actor}</span>}
                    {r.created_at && <span className="ml-auto text-xs text-muted-foreground">{fmt(r.created_at)}</span>}
                  </div>
                  {r.response && r.action !== 'start' && (
                    <p className="mt-0.5 text-xs text-muted-foreground">{r.response}</p>
                  )}
                </li>
              );
            })}
          </ol>
        </div>
      ))}
    </div>
  );
}
