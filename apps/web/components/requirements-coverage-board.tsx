'use client';

/**
 * Requirements-coverage board — how far each spec clause has been delivered.
 *
 * Renders a spec's acceptance criteria (PRD clauses) bucketed by delivery, so a non-engineer
 * sees progress at a glance: "this feature is 73% done; these clauses are met but not merged,
 * these are in progress, these haven't started." Advisory — nothing gates on it.
 */

import { useState } from 'react';
import Link from '@/components/app-link';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Loader2, RefreshCw } from 'lucide-react';

export interface CoverageSummary {
  total: number;
  waived: number;
  done: number;
  met_unmerged: number;
  in_progress: number;
  not_started: number;
  pct_done: number | null;
}

interface CoverageCriterion {
  ac_id: string;
  ref: string | null;
  description: string;
  category: string;
  status: string;
  verification_method: string | null;
  bucket: string;
  reasons: string[];
  has_issue: boolean;
  merged: boolean;
}

interface CoverageSection {
  section_id: string;
  title: string;
  status: string;
  criteria: CoverageCriterion[];
}

export interface DocumentCoverage {
  document_id: string;
  title: string;
  readiness: string;
  summary: CoverageSummary;
  sections: CoverageSection[];
}

// Bucket presentation, in the order shown in the legend.
export const BUCKETS = [
  { key: 'done', label: 'Done', color: '#10B981', hint: 'Met, and the implementing work is merged' },
  { key: 'met_unmerged', label: 'Met · not merged', color: '#3B82F6', hint: 'Met, but the implementing PR is not merged yet' },
  { key: 'in_progress', label: 'In progress', color: '#F59E0B', hint: 'An issue implements it; not met yet' },
  { key: 'not_started', label: 'Not started', color: '#94A3B8', hint: 'No issue implements this clause yet' },
  { key: 'waived', label: 'Waived', color: '#64748B', hint: 'Waived by a human — excluded from the score' },
] as const;

const bucketCfg = (k: string) => BUCKETS.find((b) => b.key === k) ?? { key: k, label: k, color: '#94A3B8', hint: '' };

/** Big headline "% done", reused on cards and full pages. */
export function DoneHeadline({ summary }: { summary: CoverageSummary }) {
  const pct = summary.pct_done;
  const denom = summary.total - summary.waived;
  const color = pct == null ? '#94A3B8' : pct >= 75 ? '#10B981' : pct >= 40 ? '#F59E0B' : '#EF4444';
  return (
    <div className="flex items-end gap-3">
      <div className="text-4xl font-bold tabular-nums leading-none" style={{ color }}>
        {pct == null ? '—' : `${pct}%`}
      </div>
      <div className="text-xs text-muted-foreground pb-0.5">
        done
        <div className="text-[11px] text-muted-foreground/70">
          {summary.done}/{denom} clause{denom === 1 ? '' : 's'}{summary.waived ? ` · ${summary.waived} waived` : ''}
        </div>
      </div>
    </div>
  );
}

/** Segmented coverage bar + legend counts. */
export function CoverageBar({ summary }: { summary: CoverageSummary }) {
  const denom = summary.total - summary.waived;
  return (
    <div>
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-muted">
        {BUCKETS.filter((b) => b.key !== 'waived').map((b) => {
          const n = (summary as any)[b.key] as number;
          if (!n || denom === 0) return null;
          return <div key={b.key} title={`${b.label}: ${n}`} style={{ width: `${(n / denom) * 100}%`, background: b.color }} />;
        })}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
        {BUCKETS.map((b) => {
          const n = (summary as any)[b.key] as number;
          return (
            <span key={b.key} className="flex items-center gap-1.5 text-[11px] text-muted-foreground" title={b.hint}>
              <span className="h-2 w-2 rounded-full" style={{ background: b.color }} />
              {b.label} <span className="tabular-nums text-foreground/70">{n ?? 0}</span>
            </span>
          );
        })}
      </div>
    </div>
  );
}

function CriterionRow({ owner, repo, c }: { owner: string; repo: string; c: CoverageCriterion }) {
  const cfg = bucketCfg(c.bucket);
  return (
    <div className="flex items-start gap-3 px-3 py-2 border-t">
      <span className="mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: cfg.color }} title={cfg.label} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          {c.ref && <span className="text-[11px] font-mono text-muted-foreground shrink-0">{c.ref}</span>}
          <span className="text-sm truncate">{c.description}</span>
        </div>
        {c.reasons.length > 0 && (
          <div className="text-[11px] text-muted-foreground/80 mt-0.5">{c.reasons.join(' · ')}</div>
        )}
      </div>
      <div className="flex items-center gap-2 shrink-0">
        <Badge variant="outline" className="text-[10px] capitalize" style={{ borderColor: cfg.color, color: cfg.color }}>
          {cfg.label}
        </Badge>
      </div>
    </div>
  );
}

interface ReleaseCoverage {
  release_id: string;
  name: string;
  state: string;
  summary: CoverageSummary;
  specs: { document_id: string; title: string; readiness: string; summary: CoverageSummary }[];
}

/** Compact release-level rollup: one "% done" across the release's specs, with a
 *  per-spec breakdown that links into each spec's coverage board. */
export function ReleaseCoverageCard({ owner, repo, releaseId }: { owner: string; repo: string; releaseId: string }) {
  const { data, isLoading } = useApiQuery<ReleaseCoverage>(
    ['release-coverage', owner, repo, releaseId],
    `/repos/${owner}/${repo}/releases/${releaseId}/requirements-coverage`,
  );
  if (isLoading) {
    return <div className="flex items-center justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  }
  if (!data || data.summary.total === 0) {
    return <p className="text-sm text-muted-foreground py-2">No acceptance criteria in this release&apos;s specs yet.</p>;
  }
  return (
    <div className="space-y-3">
      <DoneHeadline summary={data.summary} />
      <CoverageBar summary={data.summary} />
      <div className="space-y-1 pt-1">
        {data.specs.map((s) => (
          <Link key={s.document_id} href={`/${owner}/${repo}/docs/${s.document_id}/requirements-coverage`}
                className="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted/50 transition-colors">
            <span className="truncate min-w-0">{s.title}</span>
            <span className="tabular-nums text-xs text-muted-foreground shrink-0">
              {s.summary.pct_done == null ? '—' : `${s.summary.pct_done}%`}
            </span>
          </Link>
        ))}
      </div>
    </div>
  );
}

export function RequirementsCoverageBoard({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const { data, isLoading, refetch } = useApiQuery<DocumentCoverage>(
    ['requirements-coverage', owner, repo, docId],
    `/repos/${owner}/${repo}/documents/${docId}/requirements-coverage`,
  );
  const [refreshing, setRefreshing] = useState(false);

  // Reconcile PR state from GitHub (backstop for missed webhooks), then recompute.
  const refreshPRs = async () => {
    setRefreshing(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/github/reconcile-prs`, { method: 'POST' });
      await refetch();
    } catch {
      /* not connected to GitHub, or reconcile failed — coverage still renders */
    } finally {
      setRefreshing(false);
    }
  };

  if (isLoading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
      </div>
    );
  }
  if (!data) return <p className="text-sm text-muted-foreground py-8">No coverage data.</p>;

  const hasClauses = data.summary.total > 0;

  return (
    <div className="space-y-5">
      <div className="rounded-lg border p-4 space-y-3">
        <div className="flex items-start justify-between gap-3">
          <DoneHeadline summary={data.summary} />
          <Button variant="outline" size="sm" className="h-8 shrink-0" onClick={refreshPRs} disabled={refreshing}
                  title="Pull current PR state from GitHub, then recompute coverage">
            <RefreshCw className={`h-4 w-4 mr-1.5 ${refreshing ? 'animate-spin' : ''}`} /> Refresh PR state
          </Button>
        </div>
        {hasClauses && <CoverageBar summary={data.summary} />}
      </div>

      {!hasClauses ? (
        <p className="text-sm text-muted-foreground">
          This spec has no acceptance criteria yet — coverage appears once clauses are extracted and approved.
        </p>
      ) : (
        data.sections.filter((s) => s.criteria.length > 0).map((s) => (
          <div key={s.section_id} className="rounded-lg border overflow-hidden">
            <div className="flex items-center justify-between px-3 py-2 bg-muted/40">
              <span className="text-sm font-medium truncate">{s.title}</span>
              <span className="text-[11px] text-muted-foreground">{s.criteria.length} clause{s.criteria.length === 1 ? '' : 's'}</span>
            </div>
            {s.criteria.map((c) => <CriterionRow key={c.ac_id} owner={owner} repo={repo} c={c} />)}
          </div>
        ))
      )}
    </div>
  );
}
