'use client';

/**
 * Agent Pipelines list (atlas #377). Lists a workspace's pipelines; create one (→ opens the
 * React Flow builder) or open/delete existing ones. Owner-gated writes (API-enforced).
 */

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
} from '@/components/ui/dropdown-menu';
import { GitBranch, Plus, Trash2, Loader2, ArrowRight, Layers, ChevronDown, CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';

interface Pipeline {
  id: string; name: string; description: string;
  graph: { nodes?: unknown[]; edges?: unknown[] };
  updated_at: string;
}

interface SpecPipeline { id: string; name: string; graph: { nodes?: unknown[] }; is_active: boolean }

export default function PipelinesPage() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const key = ['ws-pipelines', slug];
  const { data, isLoading } = useApiQuery<Pipeline[]>(key, `/workspaces/${slug}/agent-pipelines`);
  const pipelines = data ?? [];
  const [creating, setCreating] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const create = async () => {
    setCreating(true);
    try {
      const p = await apiFetch<Pipeline>(`/workspaces/${slug}/agent-pipelines`, {
        method: 'POST', body: JSON.stringify({ name: 'Untitled pipeline', graph: { nodes: [], edges: [] } }),
      });
      router.push(`/workspaces/${slug}/pipelines/${p.id}`);
    } catch (e: any) { toast.error(e?.message || 'Failed to create pipeline'); setCreating(false); }
  };

  const remove = async (p: Pipeline) => {
    if (!window.confirm(`Delete the pipeline "${p.name}"?`)) return;
    setBusy(p.id);
    try {
      await apiFetch(`/workspaces/${slug}/agent-pipelines/${p.id}`, { method: 'DELETE' });
      toast.success('Pipeline deleted');
      qc.invalidateQueries({ queryKey: key });
    } catch (e: any) { toast.error(e?.message || 'Failed to delete'); } finally { setBusy(null); }
  };

  // ── Spec pipelines (atlas #436): workspace-authored generation-stage graphs ──
  const specKey = ['ws-spec-pipelines', slug];
  const { data: specData } = useApiQuery<SpecPipeline[]>(specKey, `/workspaces/${slug}/spec-pipeline-graphs`);
  const specPipelines = specData ?? [];
  const [specCreating, setSpecCreating] = useState(false);

  const createSpec = async (fromBuiltin: string) => {
    setSpecCreating(true);
    try {
      const p = await apiFetch<SpecPipeline>(`/workspaces/${slug}/spec-pipeline-graphs`, {
        method: 'POST', body: JSON.stringify({ name: `${fromBuiltin} (custom)`, from_builtin: fromBuiltin }),
      });
      router.push(`/workspaces/${slug}/spec-pipelines/${p.id}`);
    } catch (e: any) { toast.error(e?.message || 'Failed to create'); setSpecCreating(false); }
  };

  const removeSpec = async (p: SpecPipeline) => {
    if (!window.confirm(`Delete the spec pipeline "${p.name}"?`)) return;
    setBusy(p.id);
    try {
      await apiFetch(`/workspaces/${slug}/spec-pipeline-graphs/${p.id}`, { method: 'DELETE' });
      toast.success('Spec pipeline deleted');
      qc.invalidateQueries({ queryKey: specKey });
    } catch (e: any) { toast.error(e?.message || 'Failed to delete'); } finally { setBusy(null); }
  };

  return (
    <div className="container mx-auto max-w-5xl px-4 py-8 space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold"><GitBranch className="h-6 w-6 text-primary" /> Pipelines</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Compose your agents into an ordered/branching flow. Each node is an agent (with its
            role and capabilities); edges define the order. v1 authors and saves the pipeline.
          </p>
        </div>
        <Button onClick={create} disabled={creating} className="shrink-0 gap-2">
          {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} New pipeline
        </Button>
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>
      ) : pipelines.length === 0 ? (
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">No pipelines yet. Create one to start composing agents.</CardContent></Card>
      ) : (
        <div className="grid gap-3">
          {pipelines.map((p) => {
            const nodes = p.graph?.nodes?.length ?? 0;
            return (
              <Card key={p.id} className="transition-colors hover:border-primary/40">
                <CardHeader className="pb-3">
                  <div className="flex items-center gap-2">
                    <CardTitle className="text-base">
                      <Link href={`/workspaces/${slug}/pipelines/${p.id}`} className="hover:underline">{p.name}</Link>
                    </CardTitle>
                    <span className="text-xs text-muted-foreground">· {nodes} node{nodes === 1 ? '' : 's'}</span>
                    <div className="ml-auto flex items-center gap-1">
                      <Button asChild variant="ghost" size="sm" className="h-8 gap-1.5">
                        <Link href={`/workspaces/${slug}/pipelines/${p.id}`}>Open <ArrowRight className="h-3.5 w-3.5" /></Link>
                      </Button>
                      <Button variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive" onClick={() => remove(p)} disabled={busy === p.id}>
                        <Trash2 className="h-3.5 w-3.5" /> Delete
                      </Button>
                    </div>
                  </div>
                </CardHeader>
                {p.description && <CardContent className="pt-0 text-sm text-muted-foreground">{p.description}</CardContent>}
              </Card>
            );
          })}
        </div>
      )}

      {/* ── Spec pipelines (atlas #436) — customize the spec-generation stages ── */}
      <div className="border-t pt-6">
        <div className="flex items-start justify-between gap-4">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-semibold"><Layers className="h-5 w-5 text-primary" /> Spec pipelines</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Customize how specs are generated — reorder stages, toggle interleaving / nesting / the AC
              critic, add or remove steps. Clone a built-in to start, then Activate one to run it for this
              workspace (overrides the methodology default).
            </p>
          </div>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button disabled={specCreating} className="shrink-0 gap-2">
                {specCreating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} New spec pipeline <ChevronDown className="h-3.5 w-3.5" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={() => createSpec('interleaved-verified')}>Clone “Interleaved + verified”</DropdownMenuItem>
              <DropdownMenuItem onClick={() => createSpec('atlas-default')}>Clone “Atlas (default)”</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        {specPipelines.length === 0 ? (
          <Card className="mt-4"><CardContent className="py-8 text-center text-sm text-muted-foreground">No custom spec pipelines yet. Clone a built-in to customize the generation stages.</CardContent></Card>
        ) : (
          <div className="mt-4 grid gap-3">
            {specPipelines.map((p) => {
              const n = p.graph?.nodes?.length ?? 0;
              return (
                <Card key={p.id} className="transition-colors hover:border-primary/40">
                  <CardHeader className="pb-3">
                    <div className="flex items-center gap-2">
                      <CardTitle className="text-base">
                        <Link href={`/workspaces/${slug}/spec-pipelines/${p.id}`} className="hover:underline">{p.name}</Link>
                      </CardTitle>
                      {p.is_active && (
                        <span className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5 text-[11px] text-emerald-600 dark:text-emerald-400">
                          <CheckCircle2 className="h-3 w-3" /> Active
                        </span>
                      )}
                      <span className="text-xs text-muted-foreground">· {n} stage{n === 1 ? '' : 's'}</span>
                      <div className="ml-auto flex items-center gap-1">
                        <Button asChild variant="ghost" size="sm" className="h-8 gap-1.5">
                          <Link href={`/workspaces/${slug}/spec-pipelines/${p.id}`}>Edit <ArrowRight className="h-3.5 w-3.5" /></Link>
                        </Button>
                        <Button variant="ghost" size="sm" className="h-8 gap-1.5 text-destructive hover:text-destructive" onClick={() => removeSpec(p)} disabled={busy === p.id}>
                          <Trash2 className="h-3.5 w-3.5" /> Delete
                        </Button>
                      </div>
                    </div>
                  </CardHeader>
                </Card>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
