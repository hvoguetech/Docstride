'use client';

/**
 * Agent Pipeline builder (atlas #377) — a React Flow canvas. Drop agents as nodes, connect them
 * into an ordered/branching flow, and save the graph. Each node is one of the workspace's agents
 * (its role + capabilities come from the Agents catalog). v1 authors + persists the graph; per-
 * node execution through the RunEngine is a follow-on. Owner-gated saves (API-enforced).
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from '@/components/app-link';
import {
  ReactFlow, Background, Controls, MiniMap, addEdge, useNodesState, useEdgesState,
  Handle, Position, type Node, type Edge, type Connection as FlowConnection, type NodeProps,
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
import { Textarea } from '@/components/ui/textarea';
import {
  ChevronLeft, Plus, Save, Loader2, Bot, AlertTriangle, CheckCircle2, Play, Pause, PlayCircle, Plug,
} from 'lucide-react';
import { toast } from 'sonner';
import { validatePipeline } from '@/lib/pipeline-validate';

interface Pipeline { id: string; name: string; description: string; graph: { nodes?: Node[]; edges?: Edge[] }; }
interface Agent { key: string; display_name: string; role_key: string | null; enabled: boolean; runtime: string; }
interface Repo { name: string; workspace_id?: string | null; owner?: { username: string } | null }
interface SpecOverview { id: string; title: string; readiness: string }
interface NodeState {
  node_id: string; status: string;
  agent_key?: string | null; run_id?: string | null;
  kind?: string; action_name?: string; output?: string; error?: string | null;
}
interface PipelineRun {
  id: string; status: string; cursor: number; node_states: NodeState[];
  gate_reason: string | null; document_id: string | null; created_at: string;
}
interface Connection { id: string; connector_key: string; piece_name: string; display_name: string }
interface ActionProp { name: string; displayName: string; type: string | null; required: boolean }
interface ActionDef { name: string; displayName: string; description: string; props: ActionProp[] }

const selectCls = 'h-9 w-full rounded-md border bg-background px-2 text-sm';
const RUN_TONE: Record<string, string> = {
  completed: 'text-emerald-600 dark:text-emerald-400',
  failed: 'text-destructive',
  waiting: 'text-amber-600 dark:text-amber-400',
  running: 'text-primary',
  pending: 'text-muted-foreground',
};

function AgentNode({ data }: NodeProps) {
  const d = data as { label?: string; role?: string; prompt?: string };
  return (
    <div className="min-w-[160px] max-w-[220px] rounded-lg border bg-card px-3 py-2 shadow-sm">
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center gap-1.5 text-sm font-medium">
        <Bot className="h-3.5 w-3.5 text-primary" /> {d.label || 'agent'}
      </div>
      {d.role && <div className="mt-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">{d.role}</div>}
      {d.prompt && <div className="mt-0.5 line-clamp-2 text-[10px] text-muted-foreground">{d.prompt}</div>}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
function ConnectorNode({ data }: NodeProps) {
  const d = data as { label?: string; actionName?: string; requireApproval?: boolean };
  return (
    <div className="min-w-[160px] rounded-lg border border-amber-300/70 bg-card px-3 py-2 shadow-sm">
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center gap-1.5 text-sm font-medium">
        <Plug className="h-3.5 w-3.5 text-amber-500" /> {d.label || 'connector'}
      </div>
      <div className="mt-0.5 text-[10px] text-muted-foreground">
        {d.actionName ? d.actionName : <span className="text-destructive">no action — click to configure</span>}
        {d.requireApproval && <span className="ml-1 uppercase tracking-wide text-amber-600">· gated</span>}
      </div>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { agent: AgentNode, connector: ConnectorNode };

const rid = () => (typeof crypto !== 'undefined' && crypto.randomUUID ? crypto.randomUUID() : `n${Math.floor(Math.random() * 1e9)}`);

export default function PipelineBuilderPage() {
  const { slug, id } = useParams<{ slug: string; id: string }>();

  const { data: pipeline } = useApiQuery<Pipeline>(['ws-pipeline', slug, id], `/workspaces/${slug}/agent-pipelines/${id}`);
  const { data: agentsData } = useApiQuery<Agent[]>(['ws-agents', slug], `/workspaces/${slug}/agents`);
  const { data: connData } = useApiQuery<{ connections: Connection[] }>(['ws-connections', slug], `/workspaces/${slug}/connectors/connections`);
  const connections = useMemo(() => connData?.connections ?? [], [connData]);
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
  const [configNodeId, setConfigNodeId] = useState<string | null>(null);

  // Live validation (mirrors the server gate). Errors would block a run; warnings are advisory.
  const issues = useMemo(
    () => validatePipeline(
      nodes as { id: string; data?: { kind?: string; agentKey?: string; connectionId?: string; actionName?: string } }[],
      edges as { source: string; target: string }[], agentsByKey),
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
    (c: FlowConnection) => setEdges((eds) => addEdge({ ...c, id: rid() }, eds)),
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

  const addConnector = (conn: Connection) => {
    const nid = rid();
    setNodes((nds) => nds.concat({
      id: nid,
      type: 'connector',
      position: { x: 100 + (nds.length % 4) * 210, y: 80 + Math.floor(nds.length / 4) * 130 },
      data: {
        kind: 'connector', label: conn.display_name, connectionId: conn.id,
        connectorKey: conn.connector_key, pieceName: conn.piece_name,
        actionName: '', input: {}, requireApproval: false,
      },
    } as Node));
    setConfigNodeId(nid);   // open the config panel immediately
  };

  const saveNodeData = useCallback((nodeId: string, patch: Record<string, unknown>) => {
    setNodes((nds) => nds.map((n) => (n.id === nodeId ? { ...n, data: { ...n.data, ...patch } } : n)));
  }, [setNodes]);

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
              <Button variant="outline" size="sm" className="gap-1.5"><Plus className="h-4 w-4" /> Add node</Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="max-h-96 w-64 overflow-y-auto">
              <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Agents</DropdownMenuLabel>
              {agents.length === 0 ? (
                <div className="px-2 py-1.5 text-xs text-muted-foreground">No enabled agents in this workspace.</div>
              ) : agents.map((a) => (
                <DropdownMenuItem key={a.key} onClick={() => addAgent(a)} className="gap-2">
                  <Bot className="h-4 w-4 text-primary" /> {a.display_name}
                  <span className="ml-auto text-[10px] text-muted-foreground">{a.role_key ?? 'custom'}</span>
                </DropdownMenuItem>
              ))}
              <DropdownMenuLabel className="mt-1 text-[11px] uppercase tracking-wide text-muted-foreground">Connectors</DropdownMenuLabel>
              {connections.length === 0 ? (
                <div className="px-2 py-1.5 text-xs text-muted-foreground">No connections. Add one on the Connections page.</div>
              ) : connections.map((c) => (
                <DropdownMenuItem key={c.id} onClick={() => addConnector(c)} className="gap-2">
                  <Plug className="h-4 w-4 text-amber-500" /> {c.display_name}
                  <span className="ml-auto text-[10px] text-muted-foreground">{c.connector_key}</span>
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
          onNodeClick={(_, node) => setConfigNodeId(node.id)}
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
      {configNodeId && (() => {
        const sel = nodes.find((n) => n.id === configNodeId) ?? null;
        const isConn = (sel?.data as { kind?: string })?.kind === 'connector';
        return isConn
          ? <ConnectorConfigDialog slug={slug} node={sel} onClose={() => setConfigNodeId(null)} onSave={saveNodeData} />
          : <AgentConfigDialog node={sel} nodes={nodes} onClose={() => setConfigNodeId(null)} onSave={saveNodeData} />;
      })()}
    </div>
  );
}

// ─────────── Configure an agent-task node — instruction + data-flow refs (atlas #536) ───────────

function AgentConfigDialog({ node, nodes, onClose, onSave }: {
  node: Node | null; nodes: Node[]; onClose: () => void;
  onSave: (nodeId: string, patch: Record<string, unknown>) => void;
}) {
  const d = (node?.data ?? {}) as { label?: string; role?: string; prompt?: string };
  const [instruction, setInstruction] = useState('');
  useEffect(() => { if (node) setInstruction(d.prompt || ''); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [node?.id]);
  const others = nodes.filter((n) => n.id !== node?.id);
  const insert = (ref: string) => setInstruction((s) => s + (s && !s.endsWith(' ') && !s.endsWith('\n') ? ' ' : '') + ref);
  const save = () => { if (!node) return; onSave(node.id, { prompt: instruction }); onClose(); };
  return (
    <Dialog open={!!node} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Bot className="h-4 w-4 text-primary" /> {d.label || 'agent'}</DialogTitle>
          <DialogDescription>
            The instruction this agent runs. Reference upstream results with <code className="text-[11px]">{'{{ }}'}</code> — click a chip to insert one.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-3 py-1">
          <Textarea value={instruction} onChange={(e) => setInstruction(e.target.value)} rows={6}
                    placeholder="e.g. Summarize {{ upstream }} into 3 bullet points." />
          <div className="text-[11px] text-muted-foreground">
            <div className="mb-1 font-medium">Insert a reference:</div>
            <div className="flex flex-wrap gap-1">
              {['{{ input }}', '{{ upstream }}'].map((r) => (
                <button key={r} type="button" onClick={() => insert(r)}
                        className="rounded bg-muted px-1.5 py-0.5 hover:bg-muted-foreground/20">{r}</button>
              ))}
              {others.map((n) => {
                const label = ((n.data as { label?: string })?.label) || 'node';
                return (
                  <button key={n.id} type="button" onClick={() => insert(`{{ nodes.${n.id}.output }}`)}
                          className="rounded bg-muted px-1.5 py-0.5 hover:bg-muted-foreground/20"
                          title={`{{ nodes.${n.id}.output }}`}>{label} → output</button>
                );
              })}
            </div>
          </div>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button onClick={save} className="gap-1.5"><Save className="h-4 w-4" /> Save node</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// ─────────── Configure a connector-action node (atlas #534) ───────────

function ConnectorConfigDialog({ slug, node, onClose, onSave }: {
  slug: string; node: Node | null; onClose: () => void;
  onSave: (nodeId: string, patch: Record<string, unknown>) => void;
}) {
  const d = (node?.data ?? {}) as {
    label?: string; connectorKey?: string; connectionId?: string;
    actionName?: string; input?: Record<string, unknown>; requireApproval?: boolean;
  };
  const connectionId = d.connectionId;
  const { data: actionsResp } = useApiQuery<{ actions: ActionDef[] }>(
    ['conn-actions', slug, connectionId ?? ''],
    `/workspaces/${slug}/connectors/connections/${connectionId}/actions`,
    { enabled: !!(node && connectionId) },
  );
  const actions = useMemo(() => actionsResp?.actions ?? [], [actionsResp]);
  const [actionName, setActionName] = useState('');
  const [input, setInput] = useState<Record<string, unknown>>({});
  const [requireApproval, setRequireApproval] = useState(false);

  useEffect(() => {
    if (node) { setActionName(d.actionName || ''); setInput(d.input || {}); setRequireApproval(!!d.requireApproval); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [node?.id]);

  const action = actions.find((a) => a.name === actionName);
  const save = () => {
    if (!node) return;
    const label = `${d.connectorKey || 'connector'}${action ? ' · ' + action.displayName : ''}`;
    onSave(node.id, { actionName, input, requireApproval, label });
    onClose();
  };

  return (
    <Dialog open={!!node} onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><Plug className="h-4 w-4 text-amber-500" /> Configure {d.label || 'connector'}</DialogTitle>
          <DialogDescription>
            Pick an action and set its inputs. It runs deterministically on <code className="text-[11px]">{d.connectorKey}</code> when the pipeline reaches this node.
          </DialogDescription>
        </DialogHeader>
        <div className="max-h-[60vh] space-y-4 overflow-y-auto py-1">
          <div className="space-y-1.5">
            <Label className="text-xs font-medium">Action</Label>
            <select className={selectCls} value={actionName} onChange={(e) => { setActionName(e.target.value); setInput({}); }}>
              <option value="">Select an action…</option>
              {actions.map((a) => <option key={a.name} value={a.name}>{a.displayName}</option>)}
            </select>
            {action?.description && <p className="text-[11px] text-muted-foreground">{action.description}</p>}
          </div>
          {action && action.props.map((p) => (
            <div key={p.name} className="space-y-1">
              <Label className="text-xs font-medium">
                {p.displayName}{p.required && <span className="text-destructive"> *</span>}
                <span className="ml-1 text-[10px] font-normal text-muted-foreground">{p.type}</span>
              </Label>
              <Input
                value={(input[p.name] as string | number | undefined) ?? ''}
                type={p.type === 'NUMBER' ? 'number' : 'text'}
                placeholder={p.required ? 'required' : 'optional'}
                onChange={(e) => setInput((s) => ({
                  ...s,
                  [p.name]: p.type === 'NUMBER' ? (e.target.value === '' ? '' : Number(e.target.value)) : e.target.value,
                }))}
              />
            </div>
          ))}
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={requireApproval} onChange={(e) => setRequireApproval(e.target.checked)} className="h-3.5 w-3.5" />
            Require human approval before this action runs
          </label>
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button onClick={save} className="gap-1.5"><Save className="h-4 w-4" /> Save node</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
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
  const [mode, setMode] = useState<'general' | 'spec'>('general');
  const [input, setInput] = useState('');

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
    if (mode === 'spec' && !docId) { toast.error('Pick a spec to run against'); return; }
    setStarting(true);
    try {
      const body = mode === 'spec' ? { document_id: docId } : { input: input.trim() || undefined };
      await apiFetch(`/workspaces/${slug}/agent-pipelines/${pipelineId}/run`, {
        method: 'POST', body: JSON.stringify(body),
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
            Run the nodes in order, pausing at human gates. Choose a general run (optional starting
            input, exposed as <code className="text-[11px]">{'{{ input }}'}</code>) or target a spec.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-1">
          <div className="inline-flex rounded-md border p-0.5 text-xs">
            <button type="button" onClick={() => setMode('general')}
                    className={`rounded px-2.5 py-1 ${mode === 'general' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'}`}>General</button>
            <button type="button" onClick={() => setMode('spec')}
                    className={`rounded px-2.5 py-1 ${mode === 'spec' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'}`}>Against a spec</button>
          </div>
          {mode === 'general' ? (
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Input <span className="font-normal text-muted-foreground">(optional)</span></Label>
              <Textarea value={input} onChange={(e) => setInput(e.target.value)} rows={4}
                        placeholder="A goal or payload for the pipeline — nodes read it as {{ input }}." />
            </div>
          ) : (
            <>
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
            </>
          )}
        </div>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose} disabled={starting}>Cancel</Button>
          <Button onClick={start} disabled={starting || (mode === 'spec' && !docId)} className="gap-1.5">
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
          const connOut = r.node_states.filter((n) => n.kind === 'connector' && (n.output || n.error));
          return (
            <div key={r.id} className="space-y-0.5">
              <div className="flex items-center gap-2 text-xs">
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
              {connOut.map((n, k) => (
                <div key={k} className={`ml-5 truncate text-[11px] ${n.error ? 'text-destructive' : 'text-muted-foreground'}`}
                     title={n.error || n.output}>
                  ↳ {n.action_name || 'action'}: {n.error || n.output}
                </div>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
