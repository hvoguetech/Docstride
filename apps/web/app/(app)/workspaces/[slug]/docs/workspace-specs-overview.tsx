'use client';

/**
 * Workspace Specs overview — the portfolio rollup across EVERY project in the workspace (plus
 * repo-less specs), mirroring the per-repo Specs board's columns (readiness · AC coverage · enforced
 * · quality · updated) with a Project column. This is the workspace-level home for the view the
 * per-repo Specs tab used to provide. Read-only; data from GET /workspaces/{slug}/specs-overview.
 */

import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { Badge } from '@/components/ui/badge';
import { Loader2, Lock, FileText } from 'lucide-react';

interface SpecRow {
  id: string;
  title: string;
  readiness: string;
  is_locked: boolean;
  ac_met: number;
  ac_total: number;
  pct_enforced: number | null;
  quality_aggregate: number | null;
  updated_at: string | null;
  repository_id: string | null;
  owner: string | null;
  repo: string | null;
}

const READINESS = [
  { key: 'draft', label: 'Draft', color: '#94A3B8' },
  { key: 'in_review', label: 'In Review', color: '#F59E0B' },
  { key: 'needs_rework', label: 'Needs Rework', color: '#EF4444' },
  { key: 'agent_ready', label: 'Agent Ready', color: '#3B82F6' },
  { key: 'in_progress', label: 'In Progress', color: '#8B5CF6' },
  { key: 'done', label: 'Done', color: '#10B981' },
] as const;
const readinessCfg = (k: string) => READINESS.find((r) => r.key === k) ?? { key: k, label: k, color: '#94A3B8' };
const qualityColor = (s: number) => (s >= 75 ? '#10B981' : s >= 50 ? '#F59E0B' : '#EF4444');

function ACBar({ met, total }: { met: number; total: number }) {
  if (total === 0) return <span className="text-xs text-muted-foreground/60">—</span>;
  const pct = Math.round((met / total) * 100);
  return (
    <div className="flex items-center gap-1.5">
      <div className="h-1.5 w-16 overflow-hidden rounded-full bg-muted">
        <div className="h-full rounded-full bg-green-500" style={{ width: `${pct}%` }} />
      </div>
      <span className="text-[11px] text-muted-foreground">{met}/{total}</span>
    </div>
  );
}

function EnforcedBadge({ pct }: { pct: number | null }) {
  if (pct == null) return <span className="text-xs text-muted-foreground/60">—</span>;
  const color = pct >= 75 ? '#10B981' : pct >= 40 ? '#F59E0B' : '#EF4444';
  return (
    <Badge variant="outline" className="text-[11px] tabular-nums" style={{ borderColor: color, color }} title="Requirements enforced: passing test with teeth, merged to trunk">
      {pct}%
    </Badge>
  );
}

function QualityBadge({ score }: { score: number | null }) {
  if (score == null) return <span className="text-xs text-muted-foreground/60">—</span>;
  return (
    <Badge variant="outline" className="text-[11px]" style={{ borderColor: qualityColor(score), color: qualityColor(score) }}>
      {score}
    </Badge>
  );
}

export function WorkspaceSpecsOverview({ slug }: { slug: string }) {
  const { data, isLoading } = useApiQuery<SpecRow[]>(
    ['workspace-specs-overview', slug],
    `/workspaces/${slug}/specs-overview`,
  );
  const rows = data ?? [];

  // Repo-bound specs deep-link to their project doc page; repo-less specs open in the docs explorer.
  const docHref = (s: SpecRow) =>
    s.owner && s.repo ? `/${s.owner}/${s.repo}/docs/${s.id}` : `/workspaces/${slug}/docs`;

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (rows.length === 0) {
    return (
      <div className="flex flex-col items-center text-center py-16">
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-muted">
          <FileText className="h-6 w-6 text-muted-foreground" />
        </div>
        <p className="text-sm text-muted-foreground">No specs in this workspace yet.</p>
      </div>
    );
  }

  return (
    <div className="overflow-hidden rounded-lg border">
      <table className="w-full text-sm">
        <thead className="bg-muted/50 text-xs text-muted-foreground">
          <tr>
            <th className="px-3 py-2 text-left font-medium">Spec</th>
            <th className="px-3 py-2 text-left font-medium">Project</th>
            <th className="px-3 py-2 text-left font-medium">Readiness</th>
            <th className="px-3 py-2 text-left font-medium">AC coverage</th>
            <th className="px-3 py-2 text-left font-medium">Enforced</th>
            <th className="px-3 py-2 text-left font-medium">Quality</th>
            <th className="px-3 py-2 text-left font-medium">Updated</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s) => {
            const cfg = readinessCfg(s.readiness);
            return (
              <tr key={s.id} className="border-t hover:bg-muted/30">
                <td className="px-3 py-2">
                  <Link href={docHref(s)} className="flex items-center gap-1.5 hover:underline">
                    {s.is_locked && <Lock className="h-3 w-3 shrink-0 text-amber-500" />}
                    <span className="truncate">{s.title}</span>
                  </Link>
                </td>
                <td className="px-3 py-2 text-xs text-muted-foreground">
                  {s.owner && s.repo ? `${s.owner}/${s.repo}` : <span className="text-muted-foreground/60">unassigned</span>}
                </td>
                <td className="px-3 py-2">
                  <Badge variant="outline" className="text-[10px]" style={{ borderColor: cfg.color, color: cfg.color }}>
                    {cfg.label}
                  </Badge>
                </td>
                <td className="px-3 py-2"><ACBar met={s.ac_met} total={s.ac_total} /></td>
                <td className="px-3 py-2"><EnforcedBadge pct={s.pct_enforced} /></td>
                <td className="px-3 py-2"><QualityBadge score={s.quality_aggregate} /></td>
                <td className="px-3 py-2 text-xs text-muted-foreground">
                  {s.updated_at ? new Date(s.updated_at).toLocaleDateString() : '—'}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
