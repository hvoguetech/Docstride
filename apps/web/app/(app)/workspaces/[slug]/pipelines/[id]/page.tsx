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
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { ChevronLeft, Plus, Save, Loader2, Bot, AlertTriangle, CheckCircle2 } from 'lucide-react';
import { toast } from 'sonner';
import { validatePipeline } from '@/lib/pipeline-validate';

interface Pipeline { id: string; name: string; description: string; graph: { nodes?: Node[]; edges?: Edge[] }; }
interface Agent { key: string; display_name: string; role_key: string | null; enabled: boolean; runtime: string; }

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
          <Button onClick={save} disabled={saving} size="sm" className="gap-1.5">
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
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
    </div>
  );
}
