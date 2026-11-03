'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { CheckCircle2, AlertTriangle, Circle, Loader2, Dot, ChevronDown, ChevronRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { SideHeading } from './side-section';

// Sprint / Lifecycle rail (atlas #384): renders this issue as the gstack 7-phase sprint
// (Think → Plan → Build → Review → Test → Ship → Reflect), mapped onto the atlas primitives
// (spec, ACs, runs, PRs, release, status). Advisory — atlas's governed lifecycle in gstack's
// vocabulary; it does not run gstack's slash commands.

type PhaseStatus = 'done' | 'active' | 'blocked' | 'pending';
interface Phase {
  key: string;
  label: string;
  status: PhaseStatus;
  detail: string;
  cta?: { label: string; target: string } | null;
}
interface Lifecycle {
  issue_number: number;
  workflow: string;
  workflow_name: string;
  phases: Phase[];
  current: string | null;
  available: { slug: string; name: string }[];
}

function PhaseIcon({ status }: { status: PhaseStatus }) {
  if (status === 'done') return <CheckCircle2 className="h-4 w-4 shrink-0 text-green-600" />;
  if (status === 'active') return <Dot className="h-4 w-4 shrink-0 text-amber-500" />;
  if (status === 'blocked') return <AlertTriangle className="h-4 w-4 shrink-0 text-red-500" />;
  return <Circle className="h-4 w-4 shrink-0 text-muted-foreground/40" />;
}

const DOT: Record<PhaseStatus, string> = {
  done: 'bg-green-600',
  active: 'bg-amber-500',
  blocked: 'bg-red-500',
  pending: 'bg-muted-foreground/30',
};

export function LifecycleSection({
  owner,
  repo,
  issueNumber,
}: {
  owner: string;
  repo: string;
  issueNumber: number;
}) {
  const [data, setData] = useState<Lifecycle | null>(null);
  const [loading, setLoading] = useState(true);
  const [wf, setWf] = useState<string>('');  // '' = the project's active workflow (server default)
  const [showSteps, setShowSteps] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    const qs = wf ? `?workflow=${encodeURIComponent(wf)}` : '';
    apiFetch<Lifecycle>(`/repos/${owner}/${repo}/issues/${issueNumber}/lifecycle${qs}`)
      .then((d) => { if (alive) setData(d); })
      .catch((e) => console.error('Failed to load lifecycle', e))
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [owner, repo, issueNumber, wf]);

  const current = data?.phases.find((p) => p.key === data.current) ?? null;
  const cols = { gridTemplateColumns: `repeat(${data?.phases.length || 7}, minmax(0, 1fr))` };

  // Compact: a bar per phase with its name under it, the current phase in a line, and every phase's
  // detail one click away ("All steps").
  return (
    <section className="space-y-2">
      <SideHeading
        right={data?.available && data.available.length > 0 ? (
          <select
            value={data.workflow}
            onChange={(e) => setWf(e.target.value)}
            aria-label="Methodology / workflow"
            title="Methodology / workflow"
            className="h-6 rounded-md border border-border bg-transparent px-1 text-[11.5px] text-muted-foreground"
          >
            {data.available.map((w) => (
              <option key={w.slug} value={w.slug}>{w.name}</option>
            ))}
          </select>
        ) : (
          <span className="text-[11px] text-muted-foreground">advisory</span>
        )}
      >
        Lifecycle
      </SideHeading>

      {data && (
        <div>
          <div className="grid gap-1" style={cols}>
            {data.phases.map((p) => (
              <span
                key={p.key}
                title={`${p.label}: ${p.detail}`}
                className={cn('h-1.5 rounded-full', p.key === data.current ? 'bg-primary' : DOT[p.status])}
              />
            ))}
          </div>
          <div className="mt-1 grid gap-1 text-center text-[10.5px]" style={cols}>
            {data.phases.map((p) => (
              <span key={p.key} className={cn('truncate', p.key === data.current ? 'font-semibold text-primary dark:text-accent-foreground' : 'text-muted-foreground')}>
                {p.label}
              </span>
            ))}
          </div>
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading…
        </div>
      ) : data ? (
        <>
          {current && (
            <p className="text-[12.5px] leading-[18px] text-muted-foreground">
              <span className="font-semibold text-foreground">Now: {current.label}</span> — {current.detail}
              {current.cta && <span> · {current.cta.label}</span>}
            </p>
          )}
          <button
            type="button"
            onClick={() => setShowSteps((v) => !v)}
            aria-expanded={showSteps}
            className="inline-flex items-center gap-1 rounded text-[12px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
          >
            {showSteps ? <ChevronDown aria-hidden className="h-3.5 w-3.5" /> : <ChevronRight aria-hidden className="h-3.5 w-3.5" />}
            {showSteps ? 'Hide steps' : 'All steps'}
          </button>
          {showSteps && (
            <ul className="space-y-1.5">
              {data.phases.map((p) => (
                <li key={p.key} className="flex items-start gap-2">
                  <PhaseIcon status={p.status} />
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className={`text-xs font-medium ${p.status === 'pending' ? 'text-muted-foreground' : ''}`}>
                        {p.label}
                      </span>
                      {p.key === data.current && (
                        <span className="rounded bg-amber-100 px-1 text-[9px] font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                          now
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {p.detail}
                      {p.cta && <span> · {p.cta.label}</span>}
                    </p>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="text-[11px] text-muted-foreground">Lifecycle unavailable.</p>
      )}
    </section>
  );
}
