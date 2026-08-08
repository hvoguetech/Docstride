'use client';

import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { GitBranch } from 'lucide-react';
import { DecisionCard, type Decision } from '@/components/governance/decision-card';

/** The decisions captured in a single run — options surfaced + the choice made — for the run
 *  inspector. Renders nothing when the run has no decisions, so it stays out of the way of the
 *  many runs that never asked a question. */
export function RunDecisionsPanel({ runId }: { runId: string }) {
  const { data } = useQuery<Decision[]>({
    queryKey: ['run-decisions', runId],
    queryFn: () => apiFetch<Decision[]>(`/runs/${runId}/decisions`),
  });

  const decisions = data ?? [];
  if (decisions.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold">
          <GitBranch className="h-4 w-4" />
          Decisions
          <span className="text-xs font-normal text-muted-foreground">({decisions.length})</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-2">
        {decisions.map((d) => (
          <DecisionCard key={d.id} d={d} />
        ))}
      </CardContent>
    </Card>
  );
}
