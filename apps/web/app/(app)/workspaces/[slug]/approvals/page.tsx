'use client';

/**
 * Workspace Approvals inbox (atlas #681) — the human mirror of what the approvals agent polls over
 * MCP. Lists approval runs across the workspace, filterable by status, so a person can see what needs
 * them: "Ready for final approval" (approve & lock), "Blocked" (a question is waiting on a human),
 * "Awaiting agent" (in the agent's court). Approve / Send-back are inline for runs ready for the
 * human decision — the final approval that the agent can never do.
 */

import { useCallback, useEffect, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Loader2, ShieldCheck, Ban, GitBranch, MessageSquare, FileText } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { APPROVAL_STATUS_LABEL, APPROVAL_STATUS_BADGE } from '@/components/approvals/status';

interface Question { id: string; question: string; answer: string | null; status: string; answered_by_external: { label?: string } | null; }
interface Run {
  id: string; workflow_name: string | null; workflow_driver: string;
  document_id: string; document_title: string | null;
  current_position: number; current_stage: { name: string } | null; status: string;
  open_questions: Question[];
}

// Inbox filters (a curated subset of the run statuses, most-actionable first).
const FILTERS: { key: string; label: string }[] = [
  { key: 'awaiting_final_approval', label: 'Needs approval' },
  { key: 'blocked', label: 'Blocked' },
  { key: 'awaiting_agent', label: 'With agent' },
  { key: 'approved', label: 'Approved' },
  { key: 'needs_rework', label: 'Sent back' },
  { key: '', label: 'All' },
];

export default function WorkspaceApprovalsPage() {
  const { slug } = useParams<{ slug: string }>();
  const search = useSearchParams();
  const [filter, setFilter] = useState<string>(search.get('status') ?? 'awaiting_final_approval');
  const [runs, setRuns] = useState<Run[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);

  const base = `/workspaces/${slug}/approvals`;
  const load = useCallback(async () => {
    if (!slug) return;
    setLoading(true);
    try {
      const qs = filter ? `?status=${filter}` : '';
      const rows = await apiFetch<Run[]>(`${base}/runs${qs}`);
      setRuns(rows ?? []);
    } catch { setRuns([]); } finally { setLoading(false); }
  }, [base, slug, filter]);
  useEffect(() => { load(); }, [load]);

  const act = async (runId: string, path: string, ok: string, body?: any) => {
    setBusy(runId);
    try {
      await apiFetch(`${base}/runs/${runId}/${path}`, { method: 'POST', ...(body ? { body: JSON.stringify(body) } : {}) });
      toast.success(ok); await load();
    } catch (e: any) { toast.error(e?.message || 'Action failed'); } finally { setBusy(null); }
  };
  const approve = (id: string) => act(id, 'approve', 'Approved & locked');
  const sendBack = (id: string) => { const reason = window.prompt('Send back to the author — reason?'); if (reason) act(id, 'reject', 'Sent back for rework', { reason }); };

  return (
    <div className="mx-auto max-w-4xl space-y-5 p-4">
      <div>
        <h1 className="flex items-center gap-2 t-h1"><ShieldCheck className="h-6 w-6" /> Approvals</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Document approval runs across this workspace. An external agent drives each run through its stages;
          the final approval is yours.
        </p>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {FILTERS.map((f) => (
          <button key={f.key || 'all'} type="button" onClick={() => setFilter(f.key)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${filter === f.key
              ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:bg-muted/70'}`}>
            {f.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading…
        </div>
      ) : runs.length === 0 ? (
        <p className="py-12 text-center text-sm text-muted-foreground">Nothing here.</p>
      ) : (
        <div className="space-y-2">
          {runs.map((run) => {
            const openQ = run.open_questions.filter((q) => q.status !== 'dismissed' && q.status !== 'answered');
            return (
              <div key={run.id} className="rounded-lg border p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <Link href={`/workspaces/${slug}/docs/${run.document_id}`} className="text-sm font-medium hover:underline">
                    {run.document_title || 'Untitled document'}
                  </Link>
                  <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${APPROVAL_STATUS_BADGE[run.status] || 'bg-muted text-muted-foreground'}`}>
                    {APPROVAL_STATUS_LABEL[run.status] || run.status}
                  </span>
                  <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
                    <GitBranch className="h-3 w-3" /> {run.workflow_name || 'Workflow'}
                    {run.current_stage && ` · stage ${run.current_position + 1}: ${run.current_stage.name}`}
                  </span>
                  {run.status === 'awaiting_final_approval' && (
                    <div className="ml-auto flex items-center gap-1.5">
                      <Button size="sm" className="h-7 gap-1 px-2 text-xs" onClick={() => approve(run.id)} disabled={busy === run.id}>
                        {busy === run.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <ShieldCheck className="h-3 w-3" />} Approve &amp; lock
                      </Button>
                      <Button size="sm" variant="outline" className="h-7 gap-1 px-2 text-xs" onClick={() => sendBack(run.id)} disabled={busy === run.id}>
                        <Ban className="h-3 w-3" /> Send back
                      </Button>
                    </div>
                  )}
                </div>
                {openQ.length > 0 && (
                  <div className="mt-2 space-y-1 border-t pt-2">
                    {openQ.map((q) => (
                      <div key={q.id} className="flex items-start gap-1.5 text-xs text-muted-foreground">
                        <MessageSquare className="mt-0.5 h-3 w-3 shrink-0 text-amber-600" />
                        <span>{q.question}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
