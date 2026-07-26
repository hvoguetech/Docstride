'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { GitBranch, Loader2, Workflow } from 'lucide-react';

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

  if (!data) return null;
  return (
    <div
      className="flex items-center gap-1.5 text-xs text-muted-foreground"
      title="The project's active SDD methodology — drives the issue lifecycle rail and the default document type"
    >
      {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <GitBranch className="h-3.5 w-3.5" />}
      <span className="hidden sm:inline">Methodology</span>
      <select
        value={data.active}
        onChange={(e) => change(e.target.value)}
        disabled={saving}
        className="rounded border bg-transparent px-1.5 py-1 text-xs"
      >
        {data.available.map((w) => (
          <option key={w.slug} value={w.slug}>{w.name}</option>
        ))}
      </select>
      {pipeline && (
        <span
          className="hidden md:inline-flex items-center gap-1 rounded border px-1.5 py-1 text-[11px]"
          title={`Spec pipeline: ${pipeline.name}\nStages: ${pipeline.stages.map((s) => s.key).join(' → ')}`}
        >
          <Workflow className="h-3 w-3" />
          {pipeline.stages.length}-stage pipeline
        </span>
      )}
    </div>
  );
}
