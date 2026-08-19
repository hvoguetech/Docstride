'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Loader2, Check, X } from 'lucide-react';
import { toast } from 'sonner';

type Proposal = {
  id: string;
  kind: string;
  status: string;
  payload: Record<string, any> | null;
  rationale: string | null;
  decision_reason: string | null;
  created_at: string;
};

const STATUS_STYLES: Record<string, string> = {
  pending: 'bg-amber-100 text-amber-800',
  accepted: 'bg-green-100 text-green-700',
  rejected: 'bg-red-100 text-red-700',
  expired: 'bg-muted text-muted-foreground',
  superseded: 'bg-muted text-muted-foreground',
};

const kindLabel = (k: string) => k.replace(/_/g, ' ');

function fmt(ts: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  return isNaN(d.getTime())
    ? '—'
    : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/** "Agents propose, humans decide." Pending proposals to accept (enacts them) or reject with a
 *  reason. Accepting is human-only; a decomposition plan creates the child issues. */
export function ProposalsSection({ workspaceId }: { workspaceId?: string } = {}) {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const qc = useQueryClient();
  const [pendingOnly, setPendingOnly] = useState(true);
  const [rejectingId, setRejectingId] = useState<string | null>(null);
  const [reason, setReason] = useState('');

  // Workspace-first (atlas #644): scope by workspace when a workspaceId is given, else the repo route.
  const { data: repoObj } = useQuery<{ id: string }>({
    queryKey: ['repo', owner, repo],
    enabled: !workspaceId && !!owner && !!repo,
    queryFn: () => apiFetch<{ id: string }>(`/repos/${owner}/${repo}`),
  });
  const scopeId = workspaceId || repoObj?.id;
  const scopeQ = workspaceId ? `workspace_id=${workspaceId}` : `repository_id=${repoObj?.id}`;

  const statusQ = pendingOnly ? '&status=pending' : '';
  const { data, isLoading, isError, error } = useQuery<Proposal[]>({
    queryKey: ['proposals', scopeId, pendingOnly],
    enabled: !!scopeId,
    queryFn: () => apiFetch<Proposal[]>(`/proposals?${scopeQ}${statusQ}&limit=100`),
  });

  const decide = useMutation({
    mutationFn: (v: { id: string; decision: 'accepted' | 'rejected'; reason?: string }) =>
      apiFetch(`/proposals/${v.id}/decide`, {
        method: 'POST',
        body: JSON.stringify({ decision: v.decision, reason: v.reason || null }),
      }),
    onSuccess: (_res, v) => {
      toast.success(v.decision === 'accepted' ? 'Proposal accepted — enacted.' : 'Proposal rejected.');
      setRejectingId(null);
      setReason('');
      qc.invalidateQueries({ queryKey: ['proposals', scopeId] });
      qc.invalidateQueries({ queryKey: ['decisions', scopeId] });
      if (owner && repo) qc.invalidateQueries({ queryKey: ['issues', owner, repo] });
    },
    onError: (e: any) => toast.error(e?.message || 'Could not record the decision'),
  });

  const proposals = data ?? [];

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        What agents have proposed — “agents propose, humans decide.” Accept to enact it, or reject
        with a reason (the reason is a training signal, and lands in Decisions).
      </p>

      <div className="flex flex-wrap items-center gap-2">
        <Button variant={pendingOnly ? 'secondary' : 'outline'} size="sm" onClick={() => setPendingOnly(true)}>
          Pending
        </Button>
        <Button variant={!pendingOnly ? 'secondary' : 'outline'} size="sm" onClick={() => setPendingOnly(false)}>
          All
        </Button>
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading proposals…
        </div>
      )}
      {isError && (
        <Card className="border-destructive/40">
          <CardContent className="py-4 text-sm text-destructive">
            {(error as Error)?.message || 'Failed to load proposals.'}
          </CardContent>
        </Card>
      )}
      {!isLoading && !isError && proposals.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {pendingOnly ? 'No proposals awaiting a decision.' : 'No proposals yet.'}
          </CardContent>
        </Card>
      )}

      <div className="space-y-2">
        {proposals.map((p) => {
          const stories = p.kind === 'decomposition_plan' ? p.payload?.stories ?? [] : [];
          const enacted = p.payload?._enacted?.created_issues ?? [];
          const busy = decide.isPending && decide.variables?.id === p.id;
          return (
            <Card key={p.id}>
              <CardContent className="space-y-2 py-3">
                <div className="flex items-start justify-between gap-4">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge variant="outline" className="capitalize">{kindLabel(p.kind)}</Badge>
                      <span
                        className={`rounded px-1.5 py-0.5 text-xs font-medium capitalize ${STATUS_STYLES[p.status] ?? ''}`}
                      >
                        {p.status}
                      </span>
                      <span className="text-xs text-muted-foreground">{fmt(p.created_at)}</span>
                    </div>
                    {p.rationale && <p className="mt-1.5 break-words text-sm">{p.rationale}</p>}
                    {stories.length > 0 && (
                      <ul className="mt-1.5 list-disc pl-5 text-sm text-muted-foreground">
                        {stories.map((s: any, i: number) => (
                          <li key={i}>{s.title}</li>
                        ))}
                      </ul>
                    )}
                    {enacted.length > 0 && (
                      <p className="mt-1.5 text-xs text-green-700">
                        Created {enacted.map((e: any) => `#${e.issue_number}`).join(', ')}
                      </p>
                    )}
                    {p.status !== 'pending' && p.decision_reason && (
                      <p className="mt-1.5 text-xs text-muted-foreground">Reason: {p.decision_reason}</p>
                    )}
                  </div>
                  {p.status === 'pending' && (
                    <div className="flex shrink-0 items-center gap-1.5">
                      <Button
                        variant="outline"
                        size="sm"
                        className="gap-1.5 text-green-700"
                        disabled={busy}
                        onClick={() => decide.mutate({ id: p.id, decision: 'accepted' })}
                      >
                        {busy && decide.variables?.decision === 'accepted' ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <Check className="h-4 w-4" />
                        )}
                        Accept
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="gap-1.5 text-destructive"
                        disabled={busy}
                        onClick={() => {
                          setRejectingId(rejectingId === p.id ? null : p.id);
                          setReason('');
                        }}
                      >
                        <X className="h-4 w-4" /> Reject
                      </Button>
                    </div>
                  )}
                </div>

                {rejectingId === p.id && (
                  <div className="space-y-2 rounded-md border bg-muted/30 p-2">
                    <textarea
                      className="w-full rounded-md border bg-background p-2 text-sm"
                      rows={2}
                      placeholder="Reason for rejecting (recommended — it's a training signal)"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                    <div className="flex justify-end gap-1.5">
                      <Button variant="ghost" size="sm" onClick={() => { setRejectingId(null); setReason(''); }}>
                        Cancel
                      </Button>
                      <Button
                        variant="destructive"
                        size="sm"
                        disabled={busy}
                        onClick={() => decide.mutate({ id: p.id, decision: 'rejected', reason })}
                      >
                        {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Confirm reject'}
                      </Button>
                    </div>
                  </div>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
