'use client';

// URL-addressable decision object (decision-graph plan, Increment 2): the goal/question, its
// alternatives, the accountable owner, the choice, and the stakeholder approval state — with actions
// to Decide / Approve / Request changes / Assign owner / Reopen. This is the shared org object a
// PM links to and a stakeholder acts on.

import { useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { toast } from 'sonner';
import { relativeTime } from '@/lib/relative-time';
import { Check, Loader2, ArrowLeft, ThumbsUp, AlertTriangle, UserCog, RotateCcw } from 'lucide-react';

type Approval = {
  id: string; user_id: string; user_username: string | null;
  status: string; comment: string | null; created_at: string;
};
type DecisionDetail = {
  id: string; source: string; header: string | null; prompt: string;
  options: Array<{ label: string; description?: string | null }> | null;
  multi_select: boolean;
  chosen: { labels?: string[]; other?: string | null; notes?: string | null } | null;
  rationale: string | null; status: string;
  owner_id: string | null; owner_username: string | null;
  decided_by: string | null; decided_by_username: string | null; decided_at: string | null;
  created_at: string;
  approvals: Approval[]; approved_count: number; changes_requested_count: number;
};

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  decided: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  superseded: 'bg-muted text-muted-foreground',
};

export function DecisionDetail() {
  // Scope-agnostic: the decision is fetched by its global id; the route params only decide the "back"
  // link — workspace-level (/workspaces/{slug}/decisions) or product-level (repo governance).
  const params = useParams<{ owner?: string; repo?: string; slug?: string; id: string }>();
  const id = params.id;
  const backHref = params.slug
    ? `/workspaces/${params.slug}/decisions`
    : `/${params.owner}/${params.repo}/governance?tab=decisions`;
  const qc = useQueryClient();
  const base = `/decisions/${id}`;

  const { data: d, isLoading, isError, error } = useQuery<DecisionDetail>({
    queryKey: ['decision', id],
    queryFn: () => apiFetch<DecisionDetail>(base),
  });

  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [rationale, setRationale] = useState('');
  const [approvalComment, setApprovalComment] = useState('');
  const [ownerInput, setOwnerInput] = useState('');
  const [busy, setBusy] = useState<string | null>(null);

  const chosenLabels = useMemo(() => new Set(d?.chosen?.labels ?? []), [d]);

  const refresh = () => qc.invalidateQueries({ queryKey: ['decision', id] });

  async function act(kind: string, path: string, body?: unknown) {
    setBusy(kind);
    try {
      await apiFetch(path, { method: 'POST', ...(body ? { body: JSON.stringify(body) } : {}) });
      await refresh();
      // Keep the governance list fresh too.
      qc.invalidateQueries({ queryKey: ['decisions'] });
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Action failed');
    } finally {
      setBusy(null);
    }
  }

  const toggle = (label: string) => {
    setPicked((prev) => {
      const next = d?.multi_select ? new Set(prev) : new Set<string>();
      if (prev.has(label) && !d?.multi_select) return new Set(); // single-select: click again clears
      if (next.has(label)) next.delete(label); else next.add(label);
      return next;
    });
  };

  if (isLoading) return <div className="flex justify-center py-16"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (isError || !d) {
    return <Card className="border-destructive/40"><CardContent className="py-6 text-sm text-destructive">{(error as Error)?.message || 'Decision not found.'}</CardContent></Card>;
  }

  const pending = d.status === 'pending';

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <Link href={backHref} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Decisions
      </Link>

      {/* Header: status · owner · when */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className={`rounded px-2 py-0.5 text-xs font-medium capitalize ${STATUS_STYLE[d.status] ?? 'bg-muted'}`}>{d.status}</span>
          {d.header && <Badge variant="outline">{d.header}</Badge>}
          <Badge variant="secondary">{d.source}</Badge>
          <span className="ml-auto text-xs text-muted-foreground" title={relativeTime(d.created_at).abs}>
            created {relativeTime(d.created_at).rel}
          </span>
        </div>
        <h1 className="text-xl font-semibold leading-snug">{d.prompt}</h1>
        <div className="text-sm text-muted-foreground">
          Owner: {d.owner_username ? <span className="font-medium text-foreground">@{d.owner_username}</span> : <span className="italic">unassigned</span>}
          {d.status === 'decided' && d.decided_by_username && (
            <> · decided by <span className="font-medium text-foreground">@{d.decided_by_username}</span> <span title={relativeTime(d.decided_at).abs}>{relativeTime(d.decided_at).rel}</span></>
          )}
        </div>
      </div>

      {/* Alternatives */}
      {d.options && d.options.length > 0 && (
        <Card>
          <CardContent className="space-y-2 py-4">
            <div className="text-sm font-medium">Alternatives{pending && <span className="ml-2 text-xs font-normal text-muted-foreground">— select {d.multi_select ? 'one or more' : 'one'} to decide</span>}</div>
            <ul className="space-y-1.5">
              {d.options.map((o) => {
                const isChosen = chosenLabels.has(o.label);
                const isPicked = pending ? picked.has(o.label) : isChosen;
                return (
                  <li key={o.label}>
                    <button
                      type="button"
                      disabled={!pending}
                      onClick={() => toggle(o.label)}
                      className={`flex w-full items-start gap-2 rounded-md border px-3 py-2 text-left text-sm transition-colors ${
                        isPicked ? 'border-emerald-400 bg-emerald-50 dark:bg-emerald-950/30'
                                 : 'hover:bg-accent/40'} ${pending ? 'cursor-pointer' : 'cursor-default'}`}
                    >
                      <span className="mt-0.5 h-4 w-4 shrink-0">{isPicked && <Check className="h-4 w-4 text-emerald-600" />}</span>
                      <span className="min-w-0">
                        <span className={isPicked ? 'font-medium' : ''}>{o.label}</span>
                        {o.description && <span className="block text-xs text-muted-foreground">{o.description}</span>}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>

            {pending ? (
              <div className="space-y-2 pt-1">
                <Textarea value={rationale} onChange={(e) => setRationale(e.target.value)} rows={2}
                          placeholder="Rationale for the decision (optional)…" className="text-sm" />
                <div className="flex justify-end">
                  <Button size="sm" disabled={busy !== null || picked.size === 0}
                          onClick={() => act('decide', `${base}/decide`, { labels: [...picked], rationale: rationale || null })}>
                    {busy === 'decide' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Decide'}
                  </Button>
                </div>
              </div>
            ) : (
              <div className="flex items-center justify-between pt-1">
                {d.rationale ? <p className="text-xs text-muted-foreground">Rationale: {d.rationale}</p> : <span />}
                <Button size="sm" variant="outline" disabled={busy !== null} onClick={() => act('reopen', `${base}/reopen`)}>
                  <RotateCcw className="mr-1.5 h-3.5 w-3.5" /> Reopen
                </Button>
              </div>
            )}
            {d.chosen?.other && <p className="text-sm"><span className="text-xs font-medium uppercase text-muted-foreground">Other: </span>{d.chosen.other}</p>}
          </CardContent>
        </Card>
      )}

      {/* Owner assignment */}
      <Card>
        <CardContent className="flex flex-wrap items-end gap-2 py-4">
          <div className="min-w-0 flex-1">
            <div className="mb-1 text-sm font-medium">Owner</div>
            <Input value={ownerInput} onChange={(e) => setOwnerInput(e.target.value)}
                   placeholder={d.owner_username ? `@${d.owner_username}` : 'username'} className="h-8 text-sm" />
          </div>
          <Button size="sm" variant="outline" disabled={busy !== null || !ownerInput.trim()}
                  onClick={() => act('owner', `${base}/assign-owner`, { owner_username: ownerInput.trim() })}>
            <UserCog className="mr-1.5 h-3.5 w-3.5" /> {busy === 'owner' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Set owner'}
          </Button>
        </CardContent>
      </Card>

      {/* Approvals */}
      <Card>
        <CardContent className="space-y-3 py-4">
          <div className="flex items-center gap-2 text-sm font-medium">
            Approvals
            {d.approved_count > 0 && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-xs text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">{d.approved_count} approved</span>}
            {d.changes_requested_count > 0 && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">{d.changes_requested_count} changes requested</span>}
          </div>

          {d.approvals.length > 0 ? (
            <ul className="space-y-1.5">
              {d.approvals.map((a) => (
                <li key={a.id} className="rounded-md border px-3 py-2 text-sm">
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <span className="font-medium text-foreground">@{a.user_username ?? 'user'}</span>
                    <span className={a.status === 'approved' ? 'text-emerald-600' : a.status === 'changes_requested' ? 'text-amber-700' : ''}>
                      {a.status === 'approved' ? 'approved' : a.status === 'changes_requested' ? 'requested changes' : a.status}
                    </span>
                    <span className="ml-auto" title={relativeTime(a.created_at).abs}>{relativeTime(a.created_at).rel}</span>
                  </div>
                  {a.comment && <p className="mt-0.5 whitespace-pre-wrap">{a.comment}</p>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">No approvals yet.</p>
          )}

          <div className="space-y-2 border-t pt-3">
            <Textarea value={approvalComment} onChange={(e) => setApprovalComment(e.target.value)} rows={2}
                      placeholder="Add a comment with your verdict (optional)…" className="text-sm" />
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="outline" disabled={busy !== null}
                      onClick={() => act('changes', `${base}/approvals`, { status: 'changes_requested', comment: approvalComment || null })}>
                <AlertTriangle className="mr-1.5 h-3.5 w-3.5" /> Request changes
              </Button>
              <Button size="sm" disabled={busy !== null}
                      onClick={() => act('approve', `${base}/approvals`, { status: 'approved', comment: approvalComment || null })}>
                <ThumbsUp className="mr-1.5 h-3.5 w-3.5" /> {busy === 'approve' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Approve'}
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
