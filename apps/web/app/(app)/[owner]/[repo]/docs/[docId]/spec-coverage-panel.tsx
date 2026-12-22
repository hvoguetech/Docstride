'use client';

/**
 * Decomposition-coverage panel (atlas #361) — the "nothing silently out of scope" guarantee.
 *
 * Three states per REQUIREMENT section (prose sections excluded):
 *  - gap: no implementing issue at all → would be in no release's scope until decomposed.
 *  - unscheduled: has an issue, but that issue is in NO release (e.g. detached to the backlog)
 *    → planned yet floating; the reverse of the release AC checklist, so de-scoping issues
 *    can't silently drop a requirement off the radar.
 *  - scheduled: has an issue that lives in some release ✓.
 * Self-hides until the spec has requirement sections.
 */

import { useCallback, useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Boxes, AlertTriangle, CalendarClock, Check, Sparkles, ArrowRight } from 'lucide-react';

interface Section { section_id: string; title: string; position: number; status: string }
interface Coverage {
  requirement_sections_total: number;
  covered_count: number;
  uncovered_count: number;
  scheduled_count: number;
  unscheduled_count: number;
  gaps: Section[];
  unscheduled: Section[];
}

export function SpecCoveragePanel({
  owner, repo, docId, docTitle, refreshTick, onPlanIssues,
}: {
  owner: string; repo: string; docId: string; docTitle?: string; refreshTick?: number; onPlanIssues?: () => void;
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

  const { requirement_sections_total, covered_count, uncovered_count, unscheduled_count, gaps, unscheduled } = data;
  const allClear = uncovered_count === 0 && unscheduled_count === 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Boxes className="h-4 w-4 text-indigo-500" /> Decomposition coverage
            <span className="text-xs font-normal text-muted-foreground">
              {covered_count}/{requirement_sections_total} have an issue
              {unscheduled_count > 0 && ` · ${unscheduled_count} unscheduled`}
            </span>
          </CardTitle>
          {uncovered_count > 0 && onPlanIssues && (
            <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={onPlanIssues}>
              <Sparkles className="h-3.5 w-3.5" /> Plan issues
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-2 pt-0">
        {allClear ? (
          <div className="flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
            <Check className="h-3.5 w-3.5 shrink-0" /> Every requirement has an issue that&apos;s in a
            release — nothing is out of scope.
          </div>
        ) : (
          <>
            {uncovered_count > 0 && (
              <div className="space-y-1">
                <div className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-300">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>
                    {uncovered_count} requirement{uncovered_count === 1 ? '' : 's'} have no implementing
                    issue — they won&apos;t be in any release&apos;s scope until decomposed.
                  </span>
                </div>
                <ul className="ml-5 list-disc space-y-0.5 text-sm">
                  {gaps.map((g) => <li key={g.section_id}>{g.title}</li>)}
                </ul>
              </div>
            )}
            {unscheduled_count > 0 && (
              <div className="space-y-1">
                <div className="flex items-start gap-1.5 text-xs text-orange-700 dark:text-orange-300">
                  <CalendarClock className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>
                    {unscheduled_count} requirement{unscheduled_count === 1 ? '' : 's'} have an issue that
                    isn&apos;t in any release — planned, but currently unscheduled.
                  </span>
                </div>
                <ul className="ml-5 list-disc space-y-0.5 text-sm">
                  {unscheduled.map((s) => <li key={s.section_id}>{s.title}</li>)}
                </ul>
                <Link
                  href={`/${owner}/${repo}/issues?release=backlog&spec=${docId}${docTitle ? `&specTitle=${encodeURIComponent(docTitle)}` : ''}`}
                  className="ml-5 inline-flex items-center gap-1 text-xs font-medium text-orange-700 hover:underline dark:text-orange-300"
                >
                  Review this spec&apos;s backlog issues <ArrowRight className="h-3 w-3" />
                </Link>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
