'use client';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { GitBranch, Loader2 } from 'lucide-react';

// Active-workflow (methodology) picker for a repo (atlas #389). Persists via
// PUT /repos/{owner}/{repo}/workflow — the choice drives the issue lifecycle rail (#384/#387)
// and the default document type in the New Document dialog. `onActive` reports the active
// workflow's primary spec-template category so the page can pre-select it.

interface WorkflowInfo {
  active: string;
  name: string;
  resolved_from: string;
  templates: Record<string, string>;
  available: { slug: string; name: string }[];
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
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    apiFetch<WorkflowInfo>(`/repos/${owner}/${repo}/workflow`)
      .then((d) => { if (alive) { setData(d); onActive?.(d.templates?.spec); } })
      .catch((e) => console.error('workflow load failed', e));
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
    </div>
  );
}
