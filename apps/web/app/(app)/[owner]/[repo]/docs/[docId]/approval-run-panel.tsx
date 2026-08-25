'use client';

/**
 * Per-document approval-run control (atlas #679). Start a workspace approval workflow over this
 * document and watch it walk the gates: each stage shows its pass/fail verdict + the gate's response;
 * a blocked run shows the open question routed to the responsible person, with a Retry once resolved.
 * The final pass approves + locks the document. Renders nothing until a workspace slug is known.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { Loader2, GitBranch, Check, X, CircleDashed, Play, RotateCw } from 'lucide-react';

interface StageResult { position: number; verdict: string | null; response: string | null; question_id: string | null; }
interface Run { id: string; workflow_id: string; workflow_name: string | null; document_id: string; current_position: number; status: string; results: StageResult[]; }
interface Workflow { id: string; name: string; enabled: boolean; stages: { id: string }[]; }

const STATUS_CLS: Record<string, string> = {
  approved: 'text-emerald-600', blocked: 'text-amber-600', running: 'text-blue-600',
  cancelled: 'text-muted-foreground', rejected: 'text-destructive',
};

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

  const start = async () => {
    if (!pick) { toast.error('Pick a workflow'); return; }
    setBusy(true);
    try {
      await apiFetch(`${base}/workflows/${pick}/runs`, { method: 'POST', body: JSON.stringify({ document_id: docId }) });
      setPick(''); await load();
    } catch (e: any) { toast.error(e?.message || 'Could not start approval'); } finally { setBusy(false); }
  };

  const retry = async (runId: string) => {
    setBusy(true);
    try { await apiFetch(`${base}/runs/${runId}/retry`, { method: 'POST' }); await load(); }
    catch (e: any) { toast.error(e?.message || 'Could not retry'); } finally { setBusy(false); }
  };

  if (loading) return null;
  if (!workflows.length && !runs.length) return null;   // nothing to offer + nothing to show

  return (
    <div className="rounded-lg border p-3">
      <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
        <GitBranch className="h-3.5 w-3.5 text-muted-foreground" /> Approval workflow
      </div>

      {/* Start a new run */}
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

      {/* Runs for this doc */}
      <div className="space-y-2">
        {runs.map((run) => (
          <div key={run.id} className="rounded-md border p-2">
            <div className="flex items-center gap-2 text-xs">
              <span className="font-medium">{run.workflow_name || 'Workflow'}</span>
              <span className={`font-medium capitalize ${STATUS_CLS[run.status] || ''}`}>{run.status}</span>
              {run.status === 'blocked' && (
                <Button size="sm" variant="outline" className="ml-auto h-6 gap-1 px-1.5 text-[11px]" onClick={() => retry(run.id)} disabled={busy}>
                  <RotateCw className="h-3 w-3" /> Retry
                </Button>
              )}
            </div>
            <div className="mt-1.5 space-y-1">
              {run.results.map((r, i) => (
                <div key={i} className="flex items-start gap-1.5 text-[11px]">
                  {r.verdict === 'pass'
                    ? <Check className="mt-0.5 h-3 w-3 shrink-0 text-emerald-600" />
                    : <X className="mt-0.5 h-3 w-3 shrink-0 text-amber-600" />}
                  <div className="min-w-0">
                    <span className="text-muted-foreground">Stage {r.position + 1}:</span>{' '}
                    <span className="capitalize">{r.verdict}</span>
                    {r.response && <span className="text-muted-foreground"> — {r.response}</span>}
                    {r.verdict !== 'pass' && r.question_id && (
                      <span className="text-amber-600"> · question posted to the responsible person</span>
                    )}
                  </div>
                </div>
              ))}
              {run.status === 'blocked' && (
                <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground">
                  <CircleDashed className="h-3 w-3" /> Waiting on the open question — resolve it, then Retry.
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
