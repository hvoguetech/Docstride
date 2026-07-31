'use client';

/**
 * Decomposition-coverage panel (atlas #361) — the "nothing silently out of scope" guarantee.
 *
 * Shows which REQUIREMENT sections of the spec have no implementing issue (prose sections excluded).
 * A section with no issue is in no release's scope, so surfacing it makes the gap impossible to miss;
 * "Plan issues" opens the decomposition flow to close it. Self-hides until the spec has requirement
 * sections.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Boxes, AlertTriangle, Check, Sparkles } from 'lucide-react';

interface Gap { section_id: string; title: string; position: number; status: string }
interface Coverage {
  requirement_sections_total: number;
  covered_count: number;
  uncovered_count: number;
  gaps: Gap[];
}

export function SpecCoveragePanel({
  owner, repo, docId, refreshTick, onPlanIssues,
}: {
  owner: string; repo: string; docId: string; refreshTick?: number; onPlanIssues?: () => void;
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [data, setData] = useState<Coverage | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<Coverage>(`${base}/coverage-gaps`);
      setData(r);
    } catch { setData(null); } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load, refreshTick]);

  // Nothing to report until the spec has requirement sections (a fresh/prose-only doc → hidden).
  if (loading || !data || data.requirement_sections_total === 0) return null;

  const { requirement_sections_total, covered_count, uncovered_count, gaps } = data;
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Boxes className="h-4 w-4 text-indigo-500" /> Decomposition coverage
            <span className="text-xs font-normal text-muted-foreground">
              {covered_count}/{requirement_sections_total} sections have an issue
            </span>
          </CardTitle>
          {uncovered_count > 0 && onPlanIssues && (
            <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={onPlanIssues}>
              <Sparkles className="h-3.5 w-3.5" /> Plan issues
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="pt-0">
        {uncovered_count === 0 ? (
          <div className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
            <Check className="h-3.5 w-3.5 shrink-0" /> Every requirement section has an implementing issue — nothing is out of scope.
          </div>
        ) : (
          <div className="space-y-1.5">
            <div className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                {uncovered_count} section{uncovered_count === 1 ? '' : 's'} have no implementing issue — they won&apos;t
                be in any release&apos;s scope until decomposed.
              </span>
            </div>
            <ul className="ml-5 list-disc space-y-0.5 text-sm">
              {gaps.map((g) => <li key={g.section_id}>{g.title}</li>)}
            </ul>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
