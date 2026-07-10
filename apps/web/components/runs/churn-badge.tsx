'use client';

// Churn / "likely looping" badge (atlas #235/#237). Advisory signal — shows ONLY when
// a run is flagged (livelock/non-progress), exposing its evidence on hover so a human
// judges at a glance. It never asserts a verdict and never acts on the run.
//
// Two modes:
//   • pass `churn` (preloaded from a list payload) → renders synchronously, no fetch.
//   • pass only `runId` → fetches GET /api/v1/runs/{id}/churn lazily (run detail).

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { RefreshCw } from 'lucide-react';

export interface ChurnAnalysis {
  likely_looping: boolean;
  churn_score: number;
  test_fail_edit_cycles: number;
  error_stagnation?: { max_streak: number; signature: string | null };
  failing_step?: { step: string | null; signature: string | null };
  reasons: string[];
}

export function ChurnBadge({
  runId,
  churn,
  className = '',
}: {
  runId?: string;
  churn?: ChurnAnalysis | null;
  className?: string;
}) {
  const [data, setData] = useState<ChurnAnalysis | null>(churn ?? null);

  useEffect(() => {
    if (churn !== undefined) {
      setData(churn);
      return;
    }
    if (!runId) return;
    let cancelled = false;
    apiFetch<ChurnAnalysis>(`/runs/${runId}/churn`)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch(() => {
        /* advisory only — a failed churn probe must never disrupt the run view */
      });
    return () => {
      cancelled = true;
    };
  }, [runId, churn]);

  if (!data || !data.likely_looping) return null;

  const tip =
    data.reasons.length > 0
      ? data.reasons.join(' · ')
      : 'Repeated failures without progress';

  return (
    <span
      title={`Likely looping (advisory): ${tip}`}
      className={`inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-200 ${className}`}
    >
      <RefreshCw className="h-3 w-3" />
      Looping
      {data.churn_score > 0 && <span className="tabular-nums opacity-70">×{data.churn_score}</span>}
    </span>
  );
}

export default ChurnBadge;
