'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Check, GitBranch, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

// Active-workflow (methodology) picker for a repo (atlas #389). Persists via
// PUT /repos/{owner}/{repo}/workflow — the choice drives the issue lifecycle rail (#384/#387)
// and the default document type in the New Document dialog. `onActive` reports the active
// workflow's primary spec-template category so the page can pre-select it.
//
// It also surfaces the active SPEC PIPELINE (atlas #427) read-only: the pipeline is a property of
// the workflow, so switching the methodology also switches which staged generation pipeline runs.
// A stage-list EDITOR lands with DB-backed custom pipelines (#436); for now built-ins are read-only.

interface WorkflowInfo {
  active: string;
  name: string;
  resolved_from: string;
  templates: Record<string, string>;
  available: { slug: string; name: string }[];
}

interface PipelineStage {
  key: string;
  config: Record<string, unknown>;
}
interface Pipeline {
  slug: string;
  name: string;
  stages: PipelineStage[];
}
interface PipelinesInfo {
  active: string;
  pipelines: Pipeline[];
}

export function WorkflowPicker({
  owner,
  repo,
  onActive,
}: {
  owner: string;
  repo: string;
  onActive?: (specCategory: string | undefined) => void;
}) {
  const [data, setData] = useState<WorkflowInfo | null>(null);
  const [pipeline, setPipeline] = useState<Pipeline | null>(null);
  const [saving, setSaving] = useState(false);

  const loadPipelines = () =>
    apiFetch<PipelinesInfo>(`/repos/${owner}/${repo}/spec-pipelines`)
      .then((p) => setPipeline(p.pipelines.find((x) => x.slug === p.active) ?? null))
      .catch((e) => console.error('spec-pipelines load failed', e));

  useEffect(() => {
    let alive = true;
    apiFetch<WorkflowInfo>(`/repos/${owner}/${repo}/workflow`)
      .then((d) => { if (alive) { setData(d); onActive?.(d.templates?.spec); } })
      .catch((e) => console.error('workflow load failed', e));
    loadPipelines();
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [owner, repo]);

  const change = async (slug: string) => {
    setSaving(true);
    try {
      const d = await apiFetch<WorkflowInfo>(`/repos/${owner}/${repo}/workflow`, {
        method: 'PUT',
        body: JSON.stringify({ slug }),
      });
      setData(d);
      onActive?.(d.templates?.spec);
      await loadPipelines(); // the active pipeline follows the workflow
      toast.success(`Methodology set to ${d.name}`);
    } catch (e) {
      toast.error((e as Error)?.message || 'Failed to set methodology');
    } finally {
      setSaving(false);
    }
  };

  // Placeholder of the same size while loading, so the header doesn't jump.
  if (!data) return <div className="h-[54px] w-72 animate-pulse rounded-lg border bg-card" aria-hidden />;

  // Card in the Specs page header: the active methodology + its pipeline, with a Change menu.
  return (
    <div
      className="flex items-center gap-3 rounded-lg border bg-card py-2 pl-3 pr-2"
      title="The project's active SDD methodology — drives the issue lifecycle rail and the default document type"
    >
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-md bg-accent text-primary">
        {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <GitBranch className="h-4 w-4" />}
      </span>
      <div className="min-w-0">
        <div className="text-xs text-muted-foreground">Methodology</div>
        <div className="truncate text-sm font-medium">
          {data.name}
          {pipeline && (
            <span
              className="font-normal text-muted-foreground"
              title={`Spec pipeline: ${pipeline.name}\nStages: ${pipeline.stages.map((s) => s.key).join(' → ')}`}
            >
              {' '}· {pipeline.stages.length}-stage pipeline
            </span>
          )}
        </div>
      </div>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="sm" className="ml-2 h-8" disabled={saving}>
            Change
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-56">
          <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">
            Methodology
          </DropdownMenuLabel>
          {data.available.map((w) => (
            <DropdownMenuItem
              key={w.slug}
              onClick={() => { if (w.slug !== data.active) change(w.slug); }}
              className="justify-between gap-2"
            >
              <span className="truncate">{w.name}</span>
              {w.slug === data.active && <Check className="h-4 w-4 shrink-0" />}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
