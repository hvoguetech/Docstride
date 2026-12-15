'use client';

/**
 * Release AC exit-checklist (atlas #361, step 3).
 *
 * The "is this release actually done?" view. Scope is derived PRECISELY from the release's
 * issues — Release → issues → the sections those issues implement → the ACs on those sections
 * — NOT from every AC in every touched spec. So the checklist answers "of the acceptance
 * criteria this release is on the hook for, which are still open?" grouped by the issue that
 * owns them. Self-hides until the release's issues actually carry acceptance criteria.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { ClipboardCheck, Check, CircleDot, ShieldCheck, AlertTriangle } from 'lucide-react';
import { useIssueKey } from '@/lib/issue-key';

interface Criterion { id: string; ref: string | null; description: string; status: string; verification_method: string | null }
interface SectionGroup { section_id: string; title: string; document_id: string | null; document_title: string | null; criteria: Criterion[] }
interface IssueGroup { issue_id: string; issue_number: number | null; issue_title: string; sections: SectionGroup[]; open_count: number }
interface IssueLite { issue_id: string; issue_number: number | null; issue_title: string }
interface Checklist {
  summary: { total: number; met: number; waived: number; open: number; issues_total: number; issues_with_criteria: number };
  ready: boolean;
  groups: IssueGroup[];
  issues_without_criteria: IssueLite[];
}

const STATUS_META: Record<string, { label: string; className: string; icon: JSX.Element }> = {
  met: { label: 'Met', className: 'text-emerald-600 dark:text-emerald-400', icon: <Check className="h-3.5 w-3.5" /> },
  waived: { label: 'Waived', className: 'text-muted-foreground', icon: <ShieldCheck className="h-3.5 w-3.5" /> },
  not_met: { label: 'Open', className: 'text-amber-600 dark:text-amber-400', icon: <CircleDot className="h-3.5 w-3.5" /> },
};

export function ReleaseAcChecklist({
  owner, repo, releaseId, refreshTick,
}: {
  owner: string; repo: string; releaseId: string; refreshTick?: number;
}) {
  const issueKeyOf = useIssueKey();
  const [data, setData] = useState<Checklist | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<Checklist>(`/repos/${owner}/${repo}/releases/${releaseId}/acceptance-criteria`);
      setData(r);
    } catch { setData(null); } finally { setLoading(false); }
  }, [owner, repo, releaseId]);
  useEffect(() => { load(); }, [load, refreshTick]);

  // Nothing to attest until the release's issues actually carry acceptance criteria.
  if (loading || !data || data.summary.total === 0) return null;

  const { summary, ready, groups, issues_without_criteria } = data;
  const done = summary.met + summary.waived;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-center justify-between">
          <div>
            <CardTitle className="flex items-center gap-1.5 text-lg">
              <ClipboardCheck className="h-4 w-4 text-indigo-500" /> Acceptance criteria
            </CardTitle>
            <CardDescription>
              Derived from this release&apos;s issues — the criteria it&apos;s on the hook to verify
            </CardDescription>
          </div>
          {ready ? (
            <Badge className="gap-1 bg-emerald-600 hover:bg-emerald-600">
              <Check className="h-3.5 w-3.5" /> Ready
            </Badge>
          ) : (
            <Badge variant="outline" className="gap-1 border-amber-500/40 text-amber-600 dark:text-amber-400">
              <CircleDot className="h-3.5 w-3.5" /> {summary.open} open
            </Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* Rollup line */}
        <div className="flex items-center gap-3 text-sm">
          <span className="font-medium">{done}/{summary.total} satisfied</span>
          <span className="text-muted-foreground">
            {summary.met} met · {summary.waived} waived · {summary.open} open
          </span>
        </div>

        {/* Only the issues that still owe something — a clean release collapses to the Ready badge. */}
        {groups.filter((g) => g.open_count > 0).map((g) => (
          <div key={g.issue_id} className="rounded-md border border-border">
            <div className="flex items-center gap-2 border-b border-border bg-muted/30 px-3 py-1.5 text-sm">
              {g.issue_number != null && <span className="font-mono text-xs text-muted-foreground">{issueKeyOf(g.issue_number)}</span>}
              <span className="font-medium truncate">{g.issue_title}</span>
              <span className="ml-auto text-xs text-amber-600 dark:text-amber-400">{g.open_count} open</span>
            </div>
            <ul className="divide-y divide-border">
              {g.sections.flatMap((s) =>
                s.criteria
                  .filter((c) => c.status === 'not_met')
                  .map((c) => (
                    <li key={c.id} className="flex items-start gap-2 px-3 py-1.5 text-sm">
                      <span className={`mt-0.5 shrink-0 ${STATUS_META.not_met.className}`}>{STATUS_META.not_met.icon}</span>
                      <div className="min-w-0">
                        <div className="truncate">
                          {c.ref && <span className="font-mono text-xs text-muted-foreground">{c.ref} </span>}
                          {c.description}
                        </div>
                        <div className="text-xs text-muted-foreground truncate">{s.title}</div>
                      </div>
                    </li>
                  )),
              )}
            </ul>
          </div>
        ))}

        {ready && (
          <div className="flex items-center gap-1.5 text-sm text-emerald-600 dark:text-emerald-400">
            <Check className="h-4 w-4 shrink-0" /> Every acceptance criterion in scope is met or waived.
          </div>
        )}

        {/* Issues in scope that carry no ACs at all — could be un-speced work sneaking into the release. */}
        {issues_without_criteria.length > 0 && (
          <div className="flex items-start gap-1.5 rounded-md bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
            <span>
              {issues_without_criteria.length} issue{issues_without_criteria.length === 1 ? '' : 's'} in scope
              {' '}implement no spec section with acceptance criteria — their verification isn&apos;t tracked here.
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
