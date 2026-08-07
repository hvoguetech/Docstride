'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { CheckCircle2, AlertTriangle, Circle, Loader2, Dot } from 'lucide-react';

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

  return (
    <div className="rounded-lg border border-border p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium">Sprint lifecycle</span>
        {data?.available && data.available.length > 0 ? (
          <select
            value={data.workflow}
            onChange={(e) => setWf(e.target.value)}
            className="rounded border bg-transparent px-1 py-0.5 text-[10px] text-muted-foreground"
            title="Methodology / workflow"
          >
            {data.available.map((w) => (
              <option key={w.slug} value={w.slug}>{w.name}</option>
            ))}
          </select>
        ) : (
          <span className="text-[10px] text-muted-foreground/70">advisory</span>
        )}
      </div>

      {/* Phase rail */}
      {data && (
        <div className="flex items-center gap-1">
          {data.phases.map((p, i) => (
            <div key={p.key} className="flex flex-1 items-center">
              <div
                className={`h-1.5 flex-1 rounded-full ${DOT[p.status]} ${p.key === data.current ? 'ring-1 ring-amber-400' : ''}`}
                title={`${p.label}: ${p.detail}`}
              />
              {i < data.phases.length - 1 && <span className="w-0.5" />}
            </div>
          ))}
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading…
        </div>
      ) : data ? (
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
                    <span className="rounded bg-amber-100 px-1 text-[9px] font-medium text-amber-700 dark:bg-amber-950 dark:text-amber-400">
                      now
                    </span>
                  )}
                </div>
                <p className="text-[10px] text-muted-foreground">
                  {p.detail}
                  {p.cta && <span className="ml-1 text-muted-foreground/70">· {p.cta.label}</span>}
                </p>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-[10px] text-muted-foreground/70">Lifecycle unavailable.</p>
      )}
    </div>
  );
}
