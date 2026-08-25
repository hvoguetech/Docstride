'use client';

/**
 * Per-document approval-run control (atlas #679/#680). Start a workspace approval workflow over this
 * document and watch it progress. Agent-driven workflows (#680) are walked by an external approvals
 * agent over MCP — this panel shows where the run is (awaiting the agent / blocked on a question / ready
 * for final approval), the agent's stage decisions + rationale, and any open questions with the answer
 * + who answered. The FINAL approval is a human action here (approve & lock); a human may also reject
 * (send the doc back to the author). Renders nothing until a workspace slug is known.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { Loader2, GitBranch, Check, X, CircleDashed, Play, RotateCw, ShieldCheck, Ban, MessageSquare } from 'lucide-react';

interface StageResult { position: number; action: string | null; verdict: string | null; response: string | null; question_id: string | null; }
interface Question { id: string; ref: string | null; question: string; answer: string | null; status: string; answered_by_external: { label?: string; source?: string; id?: string } | null; }
interface Stage { position: number; name: string; criteria: string | null; }
interface Run {
  id: string; workflow_id: string; workflow_name: string | null; workflow_driver: string;
  document_id: string; current_position: number; current_stage: Stage | null; status: string;
  results: StageResult[]; open_questions: Question[];
}
interface Workflow { id: string; name: string; enabled: boolean; driver: string; stages: { id: string }[]; }

const STATUS_LABEL: Record<string, string> = {
  awaiting_agent: 'Awaiting agent', blocked: 'Blocked on a question',
  awaiting_final_approval: 'Ready for final approval', approved: 'Approved',
  needs_rework: 'Sent back for rework', running: 'Running', rejected: 'Rejected', cancelled: 'Cancelled',
};
const STATUS_CLS: Record<string, string> = {
  approved: 'text-emerald-600', blocked: 'text-amber-600', awaiting_agent: 'text-blue-600',
  awaiting_final_approval: 'text-violet-600', needs_rework: 'text-amber-600',
  cancelled: 'text-muted-foreground', rejected: 'text-destructive', running: 'text-blue-600',
};
const TERMINAL = new Set(['approved', 'rejected', 'cancelled', 'needs_rework']);

export function ApprovalRunPanel({ slug, docId }: { slug: string; docId: string }) {
  const base = `/workspaces/${slug}/approvals`;
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [wfs, rs] = await Promise.all([
        apiFetch<Workflow[]>(`${base}/workflows`).catch(() => []),
        apiFetch<Run[]>(`${base}/runs?document_id=${docId}`).catch(() => []),
      ]);
      setWorkflows((wfs ?? []).filter((w) => w.enabled && w.stages.length));
      setRuns(rs ?? []);
    } finally { setLoading(false); }
  }, [base, docId]);
  useEffect(() => { load(); }, [load]);

  const act = async (path: string, ok: string, body?: any) => {
    setBusy(true);
    try {
      await apiFetch(path, { method: 'POST', ...(body ? { body: JSON.stringify(body) } : {}) });
      toast.success(ok); await load();
    } catch (e: any) { toast.error(e?.message || 'Action failed'); } finally { setBusy(false); }
  };

  const start = () => { if (!pick) { toast.error('Pick a workflow'); return; } act(`${base}/workflows/${pick}/runs`, 'Approval started', { document_id: docId }).then(() => setPick('')); };
  const approve = (runId: string) => act(`${base}/runs/${runId}/approve`, 'Approved & locked');
  const reject = (runId: string) => { const reason = window.prompt('Send back to the author — reason?'); if (reason) act(`${base}/runs/${runId}/reject`, 'Sent back for rework', { reason }); };
  const retry = (runId: string) => act(`${base}/runs/${runId}/retry`, 'Re-evaluated');

  if (loading) return null;
  if (!workflows.length && !runs.length) return null;

  return (
    <div className="rounded-lg border p-3">
      <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
        <GitBranch className="h-3.5 w-3.5 text-muted-foreground" /> Approval workflow
      </div>

      {workflows.length > 0 && (
        <div className="mb-2 flex items-center gap-1.5">
          <select value={pick} onChange={(e) => setPick(e.target.value)}
            className="h-8 flex-1 rounded-md border border-input bg-background px-2 text-sm">
            <option value="">Start a workflow…</option>
            {workflows.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
          <Button size="sm" className="h-8 gap-1 px-2" onClick={start} disabled={busy || !pick}>
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />} Start
          </Button>
        </div>
      )}

      <div className="space-y-2">
        {runs.map((run) => (
          <div key={run.id} className="rounded-md border p-2">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="font-medium">{run.workflow_name || 'Workflow'}</span>
              <span className={`font-medium ${STATUS_CLS[run.status] || ''}`}>{STATUS_LABEL[run.status] || run.status}</span>
              {run.current_stage && !TERMINAL.has(run.status) && (
                <span className="text-muted-foreground">· stage {run.current_position + 1}: {run.current_stage.name}</span>
              )}
              <div className="ml-auto flex items-center gap-1.5">
                {run.status === 'awaiting_final_approval' && (
                  <>
                    <Button size="sm" className="h-6 gap-1 px-1.5 text-[11px]" onClick={() => approve(run.id)} disabled={busy}>
                      <ShieldCheck className="h-3 w-3" /> Approve &amp; lock
                    </Button>
                    <Button size="sm" variant="outline" className="h-6 gap-1 px-1.5 text-[11px]" onClick={() => reject(run.id)} disabled={busy}>
                      <Ban className="h-3 w-3" /> Send back
                    </Button>
                  </>
                )}
                {run.status === 'blocked' && run.workflow_driver === 'gates' && (
                  <Button size="sm" variant="outline" className="h-6 gap-1 px-1.5 text-[11px]" onClick={() => retry(run.id)} disabled={busy}>
                    <RotateCw className="h-3 w-3" /> Retry
                  </Button>
                )}
              </div>
            </div>

            {/* the agent's decisions + rationale */}
            {run.results.length > 0 && (
              <div className="mt-1.5 space-y-1">
                {run.results.map((r, i) => (
                  <div key={i} className="flex items-start gap-1.5 text-[11px]">
                    {r.action === 'reject' ? <Ban className="mt-0.5 h-3 w-3 shrink-0 text-destructive" />
                      : r.action === 'ask' || r.verdict === 'fail' ? <MessageSquare className="mt-0.5 h-3 w-3 shrink-0 text-amber-600" />
                      : <Check className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />}
                    <div className="min-w-0">
                      <span className="text-muted-foreground">Stage {r.position + 1}:</span>{' '}
                      <span className="capitalize">{r.action || r.verdict}</span>
                      {r.response && <span className="text-muted-foreground"> — {r.response}</span>}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* open questions + their answers/answerer */}
            {run.open_questions.filter((q) => q.status !== 'dismissed').length > 0 && (
              <div className="mt-1.5 space-y-1 border-t pt-1.5">
                {run.open_questions.filter((q) => q.status !== 'dismissed').map((q) => (
                  <div key={q.id} className="text-[11px]">
                    <div className="flex items-start gap-1.5">
                      <CircleDashed className={`mt-0.5 h-3 w-3 shrink-0 ${q.status === 'answered' ? 'text-emerald-600' : 'text-amber-600'}`} />
                      <span>{q.question}</span>
                    </div>
                    {q.answer && (
                      <p className="ml-4 text-muted-foreground">
                        → {q.answer}{q.answered_by_external?.label ? ` — ${q.answered_by_external.label}` : ''}
                      </p>
                    )}
                  </div>
                ))}
              </div>
            )}

            {run.status === 'awaiting_agent' && (
              <p className="mt-1.5 flex items-center gap-1.5 text-[11px] text-muted-foreground">
                <CircleDashed className="h-3 w-3" /> Waiting for the approvals agent to review this stage.
              </p>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
