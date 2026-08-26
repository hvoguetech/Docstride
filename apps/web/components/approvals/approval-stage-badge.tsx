'use client';

/**
 * Compact at-a-glance approval-stage chip for a document (atlas #681). Fetches the doc's approval
 * runs and shows the most relevant one — a live run (prefer non-terminal) as "stage name · status",
 * or a terminal one as just its status. Renders nothing when the doc has no runs, so it's safe to
 * drop next to a readiness/lock chip anywhere the workspace slug + doc id are known.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { GitBranch } from 'lucide-react';
import { APPROVAL_STATUS_LABEL, APPROVAL_STATUS_BADGE, APPROVAL_TERMINAL } from './status';

interface Run { id: string; status: string; current_position: number; current_stage: { name: string } | null; created_at?: string; }

export function ApprovalStageBadge({ slug, docId, className = '' }: { slug: string; docId: string; className?: string }) {
  const [run, setRun] = useState<Run | null>(null);

  useEffect(() => {
    if (!slug || !docId) return;
    let alive = true;
    apiFetch<Run[]>(`/workspaces/${slug}/approvals/runs?document_id=${docId}`)
      .then((rows) => {
        if (!alive) return;
        const list = rows ?? [];
        // Prefer a live (non-terminal) run; else the most recent (list is created_at desc).
        setRun(list.find((r) => !APPROVAL_TERMINAL.has(r.status)) ?? list[0] ?? null);
      })
      .catch(() => { /* no runs / not a member → show nothing */ });
    return () => { alive = false; };
  }, [slug, docId]);

  if (!run) return null;
  const live = !APPROVAL_TERMINAL.has(run.status);
  const label = live && run.current_stage
    ? `${run.current_stage.name} · ${APPROVAL_STATUS_LABEL[run.status] || run.status}`
    : (APPROVAL_STATUS_LABEL[run.status] || run.status);
  return (
    <span
      title="Approval workflow"
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${APPROVAL_STATUS_BADGE[run.status] || 'bg-muted text-muted-foreground'} ${className}`}
    >
      <GitBranch className="h-3 w-3" />
      {label}
    </span>
  );
}
