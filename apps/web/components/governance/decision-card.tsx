'use client';

import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Check } from 'lucide-react';

/** A governed decision — the options an agent surfaced + the choice a human made. Mirrors the
 *  API's DecisionResponse. Shared by the Governance surface and the per-run Decisions panel. */
export type Decision = {
  id: string;
  source: 'askuserquestion' | 'spec_mcq' | 'proposal' | 'steer' | 'manual' | 'issue_question' | string;
  source_ref: string | null;
  header: string | null;
  prompt: string;
  options: Array<{ label: string; description?: string | null; preview?: string | null }> | null;
  multi_select: boolean;
  chosen: { labels?: string[]; other?: string; notes?: string } | null;
  rationale: string | null;
  status: 'pending' | 'decided' | 'superseded' | string;
  run_id: string | null;
  issue_id?: string | null;
  decided_at: string | null;
  created_at: string;
};

const SOURCE_LABEL: Record<string, string> = {
  askuserquestion: 'In-session',
  spec_mcq: 'Spec question',
  proposal: 'Proposal',
  steer: 'Direction',
  issue_question: 'Issue question',
};

function fmt(ts: string | null): string {
  if (!ts) return '';
  const d = new Date(ts);
  return isNaN(d.getTime())
    ? ''
    : d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function DecisionCard({ d }: { d: Decision }) {
  const labels = new Set(d.chosen?.labels ?? []);
  const other = d.chosen?.other;
  const notes = d.chosen?.notes;
  const when = fmt(d.decided_at ?? d.created_at);

  return (
    <Card>
      <CardContent className="space-y-2 py-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="secondary">{SOURCE_LABEL[d.source] ?? d.source}</Badge>
          {d.header && <Badge variant="outline">{d.header}</Badge>}
          {d.multi_select && <Badge variant="outline">multi-select</Badge>}
          {d.status !== 'decided' && (
            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium capitalize text-amber-800">
              {d.status}
            </span>
          )}
          {when && <span className="ml-auto text-xs text-muted-foreground">{when}</span>}
        </div>

        <p className="break-words text-sm font-medium">{d.prompt}</p>

        {/* Options with the chosen one(s) marked — the whole point: options shown + choice made. */}
        {d.options && d.options.length > 0 && (
          <ul className="space-y-1">
            {d.options.map((o) => {
              const picked = labels.has(o.label);
              return (
                <li
                  key={o.label}
                  className={`flex items-start gap-2 rounded-md border px-2 py-1.5 text-sm ${
                    picked ? 'border-green-400 bg-green-50 dark:bg-green-950/30' : 'border-transparent'
                  }`}
                >
                  <span className="mt-0.5 h-4 w-4 shrink-0">
                    {picked && <Check className="h-4 w-4 text-green-600" />}
                  </span>
                  <span className="min-w-0">
                    <span className={picked ? 'font-medium' : ''}>{o.label}</span>
                    {o.description && (
                      <span className="block text-xs text-muted-foreground">{o.description}</span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        )}

        {/* Free-text "Other" answer (no matching option) — preserved losslessly. */}
        {other && (
          <p className="text-sm">
            <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Other: </span>
            <span className="break-words">{other}</span>
          </p>
        )}

        {/* A decision with no discrete options (e.g. a proposal rationale / promoted steer). */}
        {(!d.options || d.options.length === 0) && !other && d.status === 'decided' && labels.size > 0 && (
          <p className="text-sm text-green-700">Chosen: {[...labels].join(', ')}</p>
        )}

        {notes && <p className="text-xs text-muted-foreground">Note: {notes}</p>}
      </CardContent>
    </Card>
  );
}
