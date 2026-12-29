'use client';

/**
 * Spec Pipeline builder (atlas #436) — the React Flow canvas from the Agent Pipeline builder,
 * reused for spec-generation STAGES. Add stages from the catalog, connect handles to set order,
 * toggle each stage's config, Save, and Activate (the active graph overrides the workflow's
 * built-in spec pipeline for this workspace). Owner-gated writes (API-enforced).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from '@/components/app-link';
import {
  ReactFlow, Background, Controls, MiniMap, addEdge, useNodesState, useEdgesState,
  Handle, Position, type Node, type Edge, type Connection, type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { ChevronLeft, Plus, Save, Loader2, Layers, CheckCircle2, Power } from 'lucide-react';
import { toast } from 'sonner';

interface Graph { nodes?: Node[]; edges?: Edge[] }
interface SpecPipeline { id: string; name: string; description: string; graph: Graph; is_active: boolean }
interface StageCatalogItem { key: string; label: string; description: string }
interface PipelinesInfo { stage_catalog: StageCatalogItem[] }

// Boolean config flags a stage node may carry (only the stages that read them use them; extra keys
// are harmless). Surfaced as per-node toggles so you can turn interleaving / nesting / repair on/off.
const CONFIG_FLAGS: { key: string; label: string }[] = [
  { key: 'interleave_acs', label: 'Interleave ACs with requirements' },
  { key: 'nested', label: 'Nested per-requirement AC rows' },
  { key: 'repair', label: 'AC critic: repair coverage gaps' },
  { key: 'enabled', label: 'Stage enabled' },
];

function StageNode({ data }: NodeProps) {
  const d = data as { label?: string; stageKey?: string; config?: Record<string, unknown> };
  const active = Object.entries(d.config || {}).filter(([, v]) => v === true).map(([k]) => k);
  return (
    <div className="min-w-[170px] rounded-lg border bg-card px-3 py-2 shadow-sm">
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center gap-1.5 text-sm font-medium">
        <Layers className="h-3.5 w-3.5 text-primary" /> {d.label || d.stageKey || 'stage'}
      </div>
      {active.length > 0 && (
        <div className="mt-1 flex flex-wrap gap-1">
          {active.map((k) => (
            <span key={k} className="rounded bg-primary/10 px-1 py-0.5 text-[9px] text-primary">{k}</span>
          ))}
        </div>
      )}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { stage: StageNode };

const rid = () => (typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `n${Math.floor(Math.random() * 1e9)}`);

export default function SpecPipelineBuilderPage() {
  const { slug, id } = useParams<{ slug: string; id: string }>();

  const { data: pipeline } = useApiQuery<SpecPipeline>(['ws-spec-pipeline', slug, id], `/workspaces/${slug}/spec-pipeline-graphs/${id}`);
  const { data: info } = useApiQuery<PipelinesInfo>(['ws-spec-catalog', slug], `/workspaces/${slug}/spec-pipelines`);
  const catalog = useMemo(() => info?.stage_catalog ?? [], [info]);

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [name, setName] = useState('');
  const [active, setActive] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  useEffect(() => {
    if (pipeline && !loaded) {
      setName(pipeline.name);
      setActive(pipeline.is_active);
      setNodes((pipeline.graph?.nodes as Node[]) ?? []);
      setEdges((pipeline.graph?.edges as Edge[]) ?? []);
      setLoaded(true);
    }
  }, [pipeline, loaded, setNodes, setEdges]);

  const onConnect = useCallback((c: Connection) => setEdges((eds) => addEdge({ ...c, id: rid() }, eds)), [setEdges]);

  const addStage = (s: StageCatalogItem) => {
    setNodes((nds) => nds.concat({
      id: rid(),
      type: 'stage',
      position: { x: 100 + (nds.length % 4) * 210, y: 80 + Math.floor(nds.length / 4) * 130 },
      data: { label: s.label, stageKey: s.key, config: {} },
    } as Node));
  };

  const selected = nodes.find((n) => n.id === selectedId) || null;
  const toggleFlag = (flag: string) => {
    if (!selectedId) return;
    setNodes((nds) => nds.map((n) => {
      if (n.id !== selectedId) return n;
      const cfg = { ...((n.data as any)?.config || {}) };
      if (cfg[flag]) delete cfg[flag]; else cfg[flag] = true;
      return { ...n, data: { ...(n.data as any), config: cfg } };
    }));
  };

  const save = async (activate?: boolean) => {
    setSaving(true);
    try {
      const body: Record<string, unknown> = { name: name.trim() || 'Untitled pipeline', graph: { nodes, edges } };
      if (activate !== undefined) body.is_active = activate;
      const p = await apiFetch<SpecPipeline>(`/workspaces/${slug}/spec-pipeline-graphs/${id}`, {
        method: 'PATCH', body: JSON.stringify(body),
      });
      setActive(p.is_active);
      toast.success(activate ? 'Saved & activated — this pipeline now runs for the workspace' : 'Pipeline saved');
    } catch (e: any) { toast.error(e?.message || 'Failed to save'); } finally { setSaving(false); }
  };

  const stageCount = nodes.length;

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <Button asChild variant="ghost" size="sm" className="gap-1.5">
          <Link href={`/workspaces/${slug}/pipelines`}><ChevronLeft className="h-4 w-4" /> Pipelines</Link>
        </Button>
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Spec pipeline name" className="h-9 max-w-xs" />
        {active && (
          <span className="inline-flex items-center gap-1 rounded border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5 text-[11px] text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-3 w-3" /> Active
          </span>
        )}
        <div className="ml-auto flex items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" className="gap-1.5"><Plus className="h-4 w-4" /> Add stage</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-h-80 w-72 overflow-y-auto">
              <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Add a stage node</DropdownMenuLabel>
              {catalog.length === 0 ? (
                <div className="px-2 py-2 text-xs text-muted-foreground">Loading stage catalog…</div>
              ) : catalog.map((s) => (
                <DropdownMenuItem key={s.key} onClick={() => addStage(s)} className="flex-col items-start gap-0.5">
                  <span className="flex items-center gap-2"><Layers className="h-3.5 w-3.5 text-primary" /> {s.label}</span>
                  {s.description && <span className="pl-5 text-[10px] text-muted-foreground line-clamp-2">{s.description}</span>}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          <Button variant="outline" onClick={() => save()} disabled={saving} size="sm" className="gap-1.5">
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
          </Button>
          <Button onClick={() => save(!active)} disabled={saving} size="sm" className="gap-1.5">
            <Power className="h-4 w-4" /> {active ? 'Deactivate' : 'Activate'}
          </Button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
        <div className="min-h-0 flex-1">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={onConnect}
            onNodeClick={(_, n) => setSelectedId(n.id)}
            onPaneClick={() => setSelectedId(null)}
            nodeTypes={nodeTypes}
            fitView
          >
            <Background />
            <Controls />
            <MiniMap pannable zoomable />
          </ReactFlow>
        </div>
        {selected && (
          <div className="w-64 shrink-0 border-l p-3">
            <div className="text-xs font-medium">{(selected.data as any)?.label || (selected.data as any)?.stageKey}</div>
            <div className="mt-0.5 text-[10px] text-muted-foreground">Stage config</div>
            <div className="mt-2 space-y-2">
              {CONFIG_FLAGS.map((f) => {
                const on = Boolean(((selected.data as any)?.config || {})[f.key]);
                return (
                  <label key={f.key} className="flex cursor-pointer items-start gap-2 text-xs">
                    <input type="checkbox" checked={on} onChange={() => toggleFlag(f.key)} className="mt-0.5" />
                    <span>{f.label}<span className="ml-1 text-[10px] text-muted-foreground">({f.key})</span></span>
                  </label>
                );
              })}
            </div>
          </div>
        )}
      </div>

      <div className="border-t px-4 py-2">
        <p className="text-[11px] text-muted-foreground">
          {stageCount} stage{stageCount === 1 ? '' : 's'}. Add stages, connect handles left→right to set order,
          click a stage to toggle its config, then Save. Select a node/edge and press Backspace to remove it.
          Activate to make this the workspace&apos;s spec pipeline (overrides the methodology default).
        </p>
      </div>
    </div>
  );
}
