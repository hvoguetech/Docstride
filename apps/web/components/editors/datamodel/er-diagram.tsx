'use client';

import { memo, useCallback, useEffect, useMemo, useState } from 'react';
import {
  ReactFlow, Background, Controls, ControlButton, MiniMap, Handle, Position, MarkerType, useReactFlow, useStore, useStoreApi,
  useNodesInitialized, getViewportForBounds,
  type Node, type Edge, type NodeProps, type NodeChange, applyNodeChanges,
} from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { KeyRound, Link2, Maximize } from 'lucide-react';
import type { Theme } from '@/lib/editors/types';
import type { DMEntity, DMSchema } from './parse';
import { autoLayout, NODE_WIDTH } from './layout';

export type FieldView = 'compact' | 'standard' | 'full';

type EntityData = { entity: DMEntity; view: FieldView };

function visibleFields(entity: DMEntity, view: FieldView) {
  if (entity.kind === 'enum') return [];
  if (view === 'compact') return entity.fields.filter((f) => f.pk || f.fk);
  return entity.fields;
}

const EntityNode = memo(function EntityNode({ data }: NodeProps<Node<EntityData>>) {
  const { entity, view } = data;
  const fields = visibleFields(entity, view);
  return (
    <div className="rounded-md border bg-card text-card-foreground shadow-sm" style={{ width: NODE_WIDTH }}>
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !bg-muted-foreground" />
      <div className={`flex items-center justify-between rounded-t-md border-b px-3 py-2 text-xs font-semibold ${entity.kind === 'enum' ? 'bg-amber-500/10' : 'bg-primary/10'}`}>
        <span className="truncate">{entity.name}</span>
        <span className="text-[10px] font-normal uppercase text-muted-foreground">{entity.kind}</span>
      </div>
      <div className="py-1">
        {entity.kind === 'enum'
          ? (entity.values || []).map((v) => <div key={v} className="px-3 font-mono text-[11px] leading-[22px]">{v}</div>)
          : fields.map((f) => (
              <div key={f.name} className="flex items-center gap-1.5 px-3 font-mono text-[11px] leading-[22px]">
                {f.pk ? <KeyRound className="h-3 w-3 shrink-0 text-amber-500" /> : f.fk ? <Link2 className="h-3 w-3 shrink-0 text-sky-500" /> : <span className="w-3 shrink-0" />}
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <span className={`shrink-0 ${f.relation ? 'text-sky-500' : 'text-muted-foreground'}`}>
                  {f.type}{f.array ? '[]' : ''}{f.optional ? '?' : ''}
                </span>
                {view === 'full' && (f.unique || f.defaultValue) && (
                  <span className="shrink-0 text-[10px] text-muted-foreground">{f.unique ? 'UK ' : ''}{f.defaultValue ? `=${f.defaultValue}` : ''}</span>
                )}
              </div>
            ))}
        {entity.kind === 'model' && fields.length === 0 && <div className="px-3 text-[11px] leading-[22px] text-muted-foreground">No key fields</div>}
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !bg-muted-foreground" />
    </div>
  );
});

const nodeTypes = { entity: EntityNode };

const FIT = { padding: 0.15, minZoom: 0.1, maxZoom: 1.25 };

/** Fit all nodes into the pane. Computes the viewport directly: in @xyflow/react 12.x, fitView()
 *  only *queues* a fit that runs on the next nodes update, so with controlled nodes and nothing
 *  changing it never happens (that also breaks the stock Controls fit button). Size and nodes are
 *  read from the store at call time so a resize is never fitted with a stale width. */
function useFitAll() {
  const store = useStoreApi();
  const { getNodesBounds, setViewport } = useReactFlow();
  return useCallback((duration = 150) => {
    const { nodes, width, height } = store.getState();
    if (!nodes.length || !width || !height) return;
    const vp = getViewportForBounds(getNodesBounds(nodes), width, height, FIT.minZoom, FIT.maxZoom, FIT.padding);
    void setViewport(vp, { duration });
  }, [store, getNodesBounds, setViewport]);
}

/** Re-fits when the pane resizes (source/history toggled) or the entity set / field view changes —
 *  not on drags, so a manual arrangement isn't fought — and provides the controls' fit button. */
function FitControls({ signature, showControls }: { signature: string; showControls: boolean }) {
  const domNode = useStore((s) => s.domNode); // set by React Flow after mount — subscribe, don't read once
  const fitAll = useFitAll();
  const measured = useNodesInitialized(); // false until new nodes have real sizes
  useEffect(() => {
    if (!measured) return;
    const t = setTimeout(() => fitAll(), 60);
    return () => clearTimeout(t);
  }, [signature, measured, fitAll]);
  useEffect(() => {
    const el = domNode;
    if (!el || typeof ResizeObserver === 'undefined') return;
    let t: ReturnType<typeof setTimeout> | undefined;
    const ro = new ResizeObserver(() => { clearTimeout(t); t = setTimeout(() => fitAll(), 80); });
    ro.observe(el);
    return () => { clearTimeout(t); ro.disconnect(); };
  }, [domNode, fitAll]);
  if (!showControls) return null;
  return (
    <Controls showInteractive={false} showFitView={false}>
      <ControlButton onClick={() => fitAll()} title="Fit view" aria-label="Fit view">
        <Maximize />
      </ControlButton>
    </Controls>
  );
}

export function ERDiagram({
  schema, layout, view, theme, readOnly, onLayoutChange, interactive = true,
}: {
  schema: DMSchema;
  layout: Record<string, { x: number; y: number }>;
  view: FieldView;
  theme: Theme;
  readOnly: boolean;
  onLayoutChange?: (layout: Record<string, { x: number; y: number }>) => void;
  interactive?: boolean;
}) {
  const positions = useMemo(
    () => autoLayout(schema, (name) => {
      const e = schema.entities.find((x) => x.name === name);
      return e ? (e.kind === 'enum' ? (e.values || []).length : visibleFields(e, view).length) : 1;
    }, layout),
    [schema, layout, view],
  );

  const buildNodes = useCallback((): Node<EntityData>[] =>
    schema.entities.map((e) => ({
      id: e.name,
      type: 'entity',
      position: positions[e.name] || { x: 0, y: 0 },
      data: { entity: e, view },
      draggable: interactive && !readOnly,
    })), [schema, positions, view, interactive, readOnly]);

  const [nodes, setNodes] = useState<Node<EntityData>[]>(buildNodes);
  useEffect(() => { setNodes(buildNodes()); }, [buildNodes]);

  const edges: Edge[] = useMemo(() => schema.relations.map((r) => ({
    id: r.id,
    source: r.from,
    target: r.to,
    label: `${r.cardinality === '1-n' ? 'n : 1' : r.cardinality === 'n-n' ? 'n : n' : '1 : 1'}  ${r.label}`,
    labelStyle: { fontSize: 10 },
    labelBgPadding: [4, 2] as [number, number],
    markerEnd: { type: MarkerType.ArrowClosed },
    type: 'smoothstep',
    zIndex: 1,   // above the boxes, so a label is never hidden behind one (e.g. boxes placed by hand)
  })), [schema]);

  const onNodesChange = useCallback((changes: NodeChange<Node<EntityData>>[]) => {
    setNodes((ns) => applyNodeChanges(changes, ns));
  }, []);

  const onNodeDragStop = useCallback((_: unknown, node: Node) => {
    if (!onLayoutChange || readOnly) return;
    onLayoutChange({ ...layout, [node.id]: { x: Math.round(node.position.x), y: Math.round(node.position.y) } });
  }, [layout, onLayoutChange, readOnly]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      onNodesChange={onNodesChange}
      onNodeDragStop={onNodeDragStop}
      colorMode={theme}
      fitView
      fitViewOptions={{ padding: 0.15, maxZoom: 1.25 }}
      nodesConnectable={false}
      elementsSelectable={interactive}
      panOnDrag={interactive}
      zoomOnScroll={interactive}
      proOptions={{ hideAttribution: true }}
      minZoom={0.1}
    >
      <Background />
      <FitControls signature={`${view}|${schema.entities.map((e) => e.name).join(',')}`} showControls={interactive} />
      {interactive && <MiniMap pannable zoomable className="!bg-background" style={{ width: 140, height: 90 }} />}
    </ReactFlow>
  );
}
