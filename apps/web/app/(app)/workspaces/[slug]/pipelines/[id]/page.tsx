'use client';

/**
 * Agent Pipeline builder (atlas #377) — a React Flow canvas. Drop agents as nodes, connect them
 * into an ordered/branching flow, and save the graph. Each node is one of the workspace's agents
 * (its role + capabilities come from the Agents catalog). v1 authors + persists the graph; per-
 * node execution through the RunEngine is a follow-on. Owner-gated saves (API-enforced).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import {
  ReactFlow, Background, Controls, MiniMap, addEdge, useNodesState, useEdgesState,
  Handle, Position, type Node, type Edge, type Connection, type NodeProps,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Label } from '@/components/ui/label';
import {
  ChevronLeft, Plus, Save, Loader2, Bot, AlertTriangle, CheckCircle2, Play, Pause, PlayCircle,
} from 'lucide-react';
import { toast } from 'sonner';
import { validatePipeline } from '@/lib/pipeline-validate';

interface Pipeline { id: string; name: string; description: string; graph: { nodes?: Node[]; edges?: Edge[] }; }
interface Agent { key: string; display_name: string; role_key: string | null; enabled: boolean; runtime: string; }
interface Repo { name: string; workspace_id?: string | null; owner?: { username: string } | null }
interface SpecOverview { id: string; title: string; readiness: string }
interface NodeState { node_id: string; agent_key: string | null; run_id: string | null; status: string }
interface PipelineRun {
  id: string; status: string; cursor: number; node_states: NodeState[];
  gate_reason: string | null; document_id: string | null; created_at: string;
}

const selectCls = 'h-9 w-full rounded-md border bg-background px-2 text-sm';
const RUN_TONE: Record<string, string> = {
  completed: 'text-emerald-600 dark:text-emerald-400',
  failed: 'text-destructive',
  waiting: 'text-amber-600 dark:text-amber-400',
  running: 'text-primary',
  pending: 'text-muted-foreground',
};

function AgentNode({ data }: NodeProps) {
  const d = data as { label?: string; role?: string };
  return (
    <div className="min-w-[160px] rounded-lg border bg-card px-3 py-2 shadow-sm">
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center gap-1.5 text-sm font-medium">
        <Bot className="h-3.5 w-3.5 text-primary" /> {d.label || 'agent'}
      </div>
      {d.role && <div className="mt-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">{d.role}</div>}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { agent: AgentNode };

const rid = () => (typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `n${Math.floor(Math.random() * 1e9)}`);

export default function PipelineBuilderPage() {
  const { slug, id } = useParams<{ slug: string; id: string }>();

  const { data: pipeline } = useApiQuery<Pipeline>(['ws-pipeline', slug, id], `/workspaces/${slug}/agent-pipelines/${id}`);
  const { data: agentsData } = useApiQuery<Agent[]>(['ws-agents', slug], `/workspaces/${slug}/agents`);
  const allAgents = useMemo(() => agentsData ?? [], [agentsData]);
  const agents = allAgents.filter((a) => a.enabled);
  const agentsByKey = useMemo(
    () => Object.fromEntries(allAgents.map((a) => [a.key, { key: a.key, display_name: a.display_name, enabled: a.enabled, runtime: a.runtime }])),
    [allAgents],
  );

  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([]);
  const [name, setName] = useState('');
  const [loaded, setLoaded] = useState(false);
  const [saving, setSaving] = useState(false);
  const [runOpen, setRunOpen] = useState(false);

  // Live validation (mirrors the server gate). Errors would block a run; warnings are advisory.
  const issues = useMemo(
    () => validatePipeline(nodes as { id: string; data?: { agentKey?: string } }[], edges as { source: string; target: string }[], agentsByKey),
    [nodes, edges, agentsByKey],
  );
  const errorNodeIds = useMemo(
    () => new Set(issues.filter((i) => i.level === 'error' && i.nodeId).map((i) => i.nodeId as string)),
    [issues],
  );
  const styledNodes = useMemo(
    () => nodes.map((n) => (errorNodeIds.has(n.id) ? { ...n, className: 'rounded-lg outline outline-2 outline-destructive' } : n)),
    [nodes, errorNodeIds],
  );
  const errorCount = issues.filter((i) => i.level === 'error').length;
  const warnCount = issues.filter((i) => i.level === 'warning').length;

  useEffect(() => {
    if (pipeline && !loaded) {
      setName(pipeline.name);
      setNodes((pipeline.graph?.nodes as Node[]) ?? []);
      setEdges((pipeline.graph?.edges as Edge[]) ?? []);
      setLoaded(true);
    }
  }, [pipeline, loaded, setNodes, setEdges]);

  const onConnect = useCallback(
    (c: Connection) => setEdges((eds) => addEdge({ ...c, id: rid() }, eds)),
    [setEdges],
  );

  const addAgent = (a: Agent) => {
    setNodes((nds) => nds.concat({
      id: rid(),
      type: 'agent',
      position: { x: 100 + (nds.length % 4) * 210, y: 80 + Math.floor(nds.length / 4) * 130 },
      data: { label: a.display_name, role: a.role_key ?? 'custom', agentKey: a.key },
    } as Node));
  };

  const save = async () => {
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/agent-pipelines/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ name: name.trim() || 'Untitled pipeline', graph: { nodes, edges } }),
      });
      // Authoritative server validation (adds capability checks the client can't resolve). Saving
      // is always allowed (draft); a future run is what the errors block.
      try {
        const res = await apiFetch<{ issues: { level: string; message: string }[] }>(
          `/workspaces/${slug}/agent-pipelines/validate`,
          { method: 'POST', body: JSON.stringify({ graph: { nodes, edges } }) },
        );
        const errs = (res.issues || []).filter((i) => i.level === 'error');
        if (errs.length) toast.warning(`Saved — but ${errs.length} validation error${errs.length === 1 ? '' : 's'} (a run stays blocked until fixed).`);
        else toast.success('Pipeline saved');
      } catch { toast.success('Pipeline saved'); }
    } catch (e: any) { toast.error(e?.message || 'Failed to save'); } finally { setSaving(false); }
  };

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <Button asChild variant="ghost" size="sm" className="gap-1.5">
          <Link href={`/workspaces/${slug}/pipelines`}><ChevronLeft className="h-4 w-4" /> Pipelines</Link>
        </Button>
        <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Pipeline name" className="h-9 max-w-xs" />
        <div className="ml-auto flex items-center gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" className="gap-1.5"><Plus className="h-4 w-4" /> Add agent</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-h-80 w-64 overflow-y-auto">
              <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Add an agent node</DropdownMenuLabel>
              {agents.length === 0 ? (
                <div className="px-2 py-2 text-xs text-muted-foreground">No enabled agents in this workspace.</div>
              ) : agents.map((a) => (
                <DropdownMenuItem key={a.key} onClick={() => addAgent(a)} className="gap-2">
                  <Bot className="h-4 w-4 text-primary" /> {a.display_name}
                  <span className="ml-auto text-[10px] text-muted-foreground">{a.role_key ?? 'custom'}</span>
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
          <Button onClick={save} disabled={saving} size="sm" variant="outline" className="gap-1.5">
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
          </Button>
          <Button onClick={() => setRunOpen(true)} disabled={errorCount > 0} size="sm" className="gap-1.5"
                  title={errorCount > 0 ? 'Fix validation errors before running' : 'Run this pipeline against a spec'}>
            <Play className="h-4 w-4" /> Run
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1">
        <ReactFlow
          nodes={styledNodes}
          edges={edges}
          onNodesChange={onNodesChange}
          onEdgesChange={onEdgesChange}
          onConnect={onConnect}
          nodeTypes={nodeTypes}
          fitView
        >
          <Background />
          <Controls />
          <MiniMap pannable zoomable />
        </ReactFlow>
      </div>

      <div className="border-t px-4 py-2">
        {issues.length === 0 ? (
          <span className="inline-flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
            <CheckCircle2 className="h-3.5 w-3.5" /> Pipeline looks valid.
          </span>
        ) : (
          <details className="group">
            <summary className="flex cursor-pointer list-none items-center gap-2 text-xs">
              {errorCount > 0 && (
                <span className="inline-flex items-center gap-1 font-medium text-destructive">
                  <AlertTriangle className="h-3.5 w-3.5" /> {errorCount} error{errorCount === 1 ? '' : 's'}
                </span>
              )}
              {warnCount > 0 && (
                <span className="inline-flex items-center gap-1 text-amber-600 dark:text-amber-400">
                  <AlertTriangle className="h-3.5 w-3.5" /> {warnCount} warning{warnCount === 1 ? '' : 's'}
                </span>
              )}
              <span className="text-muted-foreground group-open:hidden">· show</span>
              <span className="hidden text-muted-foreground group-open:inline">· hide</span>
            </summary>
            <ul className="mt-2 max-h-28 space-y-1 overflow-y-auto">
              {issues.map((i, idx) => (
                <li key={idx} className="flex items-start gap-1.5 text-xs">
                  <AlertTriangle className={`mt-0.5 h-3 w-3 shrink-0 ${i.level === 'error' ? 'text-destructive' : 'text-amber-500'}`} />
                  <span className={i.level === 'error' ? '' : 'text-muted-foreground'}>{i.message}</span>
                </li>
              ))}
            </ul>
          </details>
        )}
        <p className="mt-1 text-[11px] text-muted-foreground">
          Drag agents onto the canvas, connect handles to set order/branches, then Save. Select a node/edge and press Backspace to remove it.
        </p>
      </div>

      <RunsPanel slug={slug} pipelineId={id} />
      <RunDialog slug={slug} pipelineId={id} open={runOpen} onClose={() => setRunOpen(false)} />
    </div>
  );
}

// ─────────── Run a pipeline against a target spec (atlas #377) ───────────

function RunDialog({ slug, pipelineId, open, onClose }: { slug: string; pipelineId: string; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const { data: wsResp } = useApiQuery<{ workspaces: { id: string; slug: string }[] }>(['workspaces'], '/workspaces');
  const wsId = wsResp?.workspaces?.find((w) => w.slug === slug)?.id;
  const { data: reposResp } = useApiQuery<{ repositories: Repo[] }>(['repos-all'], '/repos');
  const repos = useMemo(
    () => (reposResp?.repositories ?? []).filter((r) => r.owner?.username && (!wsId || r.workspace_id === wsId)),
    [reposResp, wsId],
  );
  const [repo, setRepo] = useState('');
  const [specs, setSpecs] = useState<SpecOverview[]>([]);
  const [docId, setDocId] = useState('');
  const [starting, setStarting] = useState(false);

  useEffect(() => { if (open && repos[0]) setRepo(`${repos[0].owner!.username}/${repos[0].name}`); }, [open, repos]);
  useEffect(() => {
    if (!open || !repo) { setSpecs([]); return; }
    const [o, n] = repo.split('/');
    let cancelled = false;
    apiFetch<SpecOverview[]>(`/repos/${o}/${n}/documents/specs-overview`)
      .then((rows) => { if (!cancelled) { const list = Array.isArray(rows) ? rows : []; setSpecs(list); setDocId(list[0]?.id ?? ''); } })
      .catch(() => { if (!cancelled) { setSpecs([]); setDocId(''); } });
    return () => { cancelled = true; };
  }, [open, repo]);

  const start = async () => {
    if (!docId) { toast.error('Pick a spec to run against'); return; }
    setStarting(true);
    try {
      await apiFetch(`/workspaces/${slug}/agent-pipelines/${pipelineId}/run`, {
        method: 'POST', body: JSON.stringify({ document_id: docId }),
      });
      toast.success('Pipeline run started');
      qc.invalidateQueries({ queryKey: ['pipeline-runs', slug, pipelineId] });
      onClose();
    } catch (e: any) {
      const d = e?.detail ?? e?.message;
      toast.error(typeof d === 'object' ? (d.message || 'Failed to start') : (d || 'Failed to start'));
    } finally { setStarting(false); }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Play className="h-4 w-4" /> Run pipeline</DialogTitle>
          <DialogDescription>
            Run this pipeline against a spec. It executes each phase in order and pauses at the human
            gates (e.g. planning waits until the spec is approved).
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-1">
          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Project</Label>
            {repos.length === 0 ? (
              <p className="text-xs text-muted-foreground">No projects in this workspace.</p>
            ) : (
              <select className={selectCls} value={repo} onChange={(e) => setRepo(e.target.value)}>
                {repos.map((r) => { const k = `${r.owner!.username}/${r.name}`; return <option key={k} value={k}>{r.name}</option>; })}
              </select>
            )}
          </div>
          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Spec</Label>
            <select className={selectCls} value={docId} onChange={(e) => setDocId(e.target.value)} disabled={!specs.length}>
              {specs.length === 0 ? <option value="">No specs in this project</option>
                : specs.map((s) => <option key={s.id} value={s.id}>{s.title || 'Untitled'} — {s.readiness}</option>)}
            </select>
          </div>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={starting}>Cancel</Button>
          <Button onClick={start} disabled={starting || !docId} className="gap-1.5">
            {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />} Start run
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function RunsPanel({ slug, pipelineId }: { slug: string; pipelineId: string }) {
  const qc = useQueryClient();
  // Poll while any run is active so status/node-state updates land live.
  const { data } = useApiQuery<PipelineRun[]>(['pipeline-runs', slug, pipelineId],
    `/workspaces/${slug}/agent-pipelines/${pipelineId}/runs`, { refetchInterval: 4000 });
  const runs = data ?? [];
  const [resuming, setResuming] = useState<string | null>(null);
  if (runs.length === 0) return null;

  const resume = async (r: PipelineRun) => {
    setResuming(r.id);
    try {
      await apiFetch(`/workspaces/${slug}/agent-pipelines/${pipelineId}/runs/${r.id}/resume`, { method: 'POST' });
      toast.success('Resumed');
      qc.invalidateQueries({ queryKey: ['pipeline-runs', slug, pipelineId] });
    } catch (e: any) { toast.error(e?.message || 'Failed to resume'); } finally { setResuming(null); }
  };

  return (
    <div className="max-h-40 overflow-y-auto border-t px-4 py-2">
      <div className="mb-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">Runs</div>
      <div className="space-y-1.5">
        {runs.map((r) => {
          const done = r.node_states.filter((n) => n.status === 'completed').length;
          return (
            <div key={r.id} className="flex items-center gap-2 text-xs">
              <span className={`inline-flex items-center gap-1 font-medium ${RUN_TONE[r.status] || ''}`}>
                {r.status === 'waiting' ? <Pause className="h-3 w-3" /> : r.status === 'running' ? <Loader2 className="h-3 w-3 animate-spin" /> : <CheckCircle2 className="h-3 w-3" />}
                {r.status}
              </span>
              <span className="text-muted-foreground">{done}/{r.node_states.length || '?'} phases</span>
              {r.gate_reason && <span className="truncate text-amber-600 dark:text-amber-400">· {r.gate_reason}</span>}
              {r.status === 'waiting' && (
                <Button size="sm" variant="ghost" className="ml-auto h-6 gap-1 px-2 text-[11px]" onClick={() => resume(r)} disabled={resuming === r.id}>
                  {resuming === r.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <PlayCircle className="h-3 w-3" />} Resume
                </Button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
