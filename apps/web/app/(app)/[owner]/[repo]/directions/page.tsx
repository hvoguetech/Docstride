'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Compass, Loader2, ArrowUpCircle, Check, Repeat, MessageSquarePlus } from 'lucide-react';
import { toast } from 'sonner';

type Direction = {
  text: string;
  occurrences: number;
  distinct_runs: number;
  subtypes: string[];
  first_seen: string | null;
  last_seen: string | null;
  example_run_ids: string[];
};

type DirectionsResponse = {
  subtypes: string[];
  min_occurrences: number;
  clustered: boolean;
  scanned: number;
  candidates_total: number;
  candidates_truncated: boolean;
  directions: Direction[];
  total: number;
};

type PromoteResponse = { document_id: string; title: string; created: boolean };

function fmt(ts: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  return isNaN(d.getTime()) ? '—' : d.toLocaleDateString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
  });
}

export default function DirectionsPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const qc = useQueryClient();

  // Recurring-only = min_occurrences 2; otherwise the full recent digest.
  const [recurringOnly, setRecurringOnly] = useState(false);
  const [includeKickoff, setIncludeKickoff] = useState(false);
  const [promoted, setPromoted] = useState<Record<string, string>>({}); // text -> doc id

  const subtypes = includeKickoff ? 'steer,interrupt,kickoff' : 'steer,interrupt';
  const minOccurrences = recurringOnly ? 2 : 1;

  const query = new URLSearchParams({
    owner, repo, subtypes,
    min_occurrences: String(minOccurrences),
    limit: '100',
  }).toString();

  const { data, isLoading, isError, error, isFetching, refetch } =
    useQuery<DirectionsResponse>({
      queryKey: ['directions', owner, repo, subtypes, minOccurrences],
      queryFn: () => apiFetch<DirectionsResponse>(`/repos/${owner}/${repo}/context/directions?${query}`),
    });

  const promote = useMutation({
    mutationFn: (text: string) =>
      apiFetch<PromoteResponse>(`/repos/${owner}/${repo}/context/directions/promote`, {
        method: 'POST',
        body: JSON.stringify({ text }),
      }),
    onSuccess: (res, text) => {
      setPromoted((prev) => ({ ...prev, [text]: res.document_id }));
      toast.success(
        res.created
          ? `Promoted to standing guidance: "${res.title}"`
          : `Already promoted: "${res.title}"`
      );
      // The new context unit is now a Spec/Doc — refresh those lists if cached.
      qc.invalidateQueries({ queryKey: ['documents', owner, repo] });
    },
    onError: (e: any) => toast.error(e?.message || 'Could not promote this direction'),
  });

  const directions = data?.directions ?? [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold">
            <Compass className="h-6 w-6" />
            Directions
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            The course-corrections people keep giving agents in this project, mined from run
            telemetry. Promote one to make it standing guidance that every future run sees.
          </p>
        </div>
        <Button variant="ghost" size="sm" onClick={() => refetch()} disabled={isFetching}>
          {isFetching ? <Loader2 className="h-4 w-4 animate-spin" /> : '↻'}
        </Button>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant={recurringOnly ? 'secondary' : 'outline'}
          size="sm"
          className="gap-1.5"
          onClick={() => setRecurringOnly((v) => !v)}
        >
          <Repeat className="h-4 w-4" />
          {recurringOnly ? 'Recurring only' : 'All directions'}
        </Button>
        <Button
          variant={includeKickoff ? 'secondary' : 'outline'}
          size="sm"
          className="gap-1.5"
          onClick={() => setIncludeKickoff((v) => !v)}
        >
          <MessageSquarePlus className="h-4 w-4" />
          {includeKickoff ? 'Including opening asks' : 'Steers + interrupts'}
        </Button>
      </div>

      {/* States */}
      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading directions…
        </div>
      )}
      {isError && (
        <Card className="border-destructive/40">
          <CardContent className="py-4 text-sm text-destructive">
            {(error as any)?.message || 'Failed to load directions.'}
          </CardContent>
        </Card>
      )}

      {!isLoading && !isError && directions.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No directions captured yet. Once local Claude Code sessions are captured for this
            project (see the telemetry setup), the steers people give agents show up here.
          </CardContent>
        </Card>
      )}

      {/* List */}
      <div className="space-y-2">
        {directions.map((d, i) => {
          const promotedId = promoted[d.text];
          const isPromoting = promote.isPending && promote.variables === d.text;
          return (
            <Card key={`${d.text}-${i}`}>
              <CardContent className="flex items-start justify-between gap-4 py-3">
                <div className="min-w-0 flex-1">
                  <p className="break-words text-sm">{d.text}</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                    <Badge variant="secondary">×{d.occurrences}</Badge>
                    <Badge variant="outline">{d.distinct_runs} run{d.distinct_runs === 1 ? '' : 's'}</Badge>
                    {d.subtypes.map((s) => (
                      <Badge key={s} variant="outline" className="capitalize">{s}</Badge>
                    ))}
                    <span>last {fmt(d.last_seen)}</span>
                  </div>
                </div>
                {promotedId ? (
                  <Button variant="ghost" size="sm" className="gap-1.5 text-green-600" disabled>
                    <Check className="h-4 w-4" /> Promoted
                  </Button>
                ) : (
                  <Button
                    variant="outline"
                    size="sm"
                    className="gap-1.5"
                    disabled={isPromoting}
                    onClick={() => promote.mutate(d.text)}
                    title="Promote to a durable context unit that future runs retrieve"
                  >
                    {isPromoting ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUpCircle className="h-4 w-4" />}
                    Promote
                  </Button>
                )}
              </CardContent>
            </Card>
          );
        })}
      </div>

      {data?.candidates_truncated && (
        <p className="text-xs text-muted-foreground">
          Showing the most recent {data.scanned} captured directions (older ones not scanned).
        </p>
      )}
    </div>
  );
}
