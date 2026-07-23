'use client';

// The active spec's neighborhood as a React Flow graph. Nodes come from the backend without
// positions, so we lay them out radially: the spec at the center, everything else on a ring.
// Loaded client-only (next/dynamic ssr:false) from builder-context so it never server-prerenders.

import { useMemo, type CSSProperties } from 'react';
import { ReactFlow, Background, Controls, type Node, type Edge } from '@xyflow/react';
import '@xyflow/react/dist/style.css';

interface GNode { id: string; type: string; label: string; href?: string }
interface GEdge { source: string; target: string; kind: string }

const TYPE_STYLE: Record<string, CSSProperties> = {
  spec: { background: 'hsl(var(--primary))', color: 'hsl(var(--primary-foreground))', border: 'none', fontWeight: 600 },
  doc: { background: '#eef2ff', borderColor: '#c7d2fe' },
  issue: { background: '#ecfdf5', borderColor: '#6ee7b7' },
  pr: { background: '#faf5ff', borderColor: '#e9d5ff' },
};

const trunc = (s: string, n = 34) => (s.length > n ? s.slice(0, n) + '…' : s);

export default function BuilderContextGraph({ nodes: gnodes, edges: gedges }: { nodes: GNode[]; edges: GEdge[] }) {
  const hrefById = useMemo(() => Object.fromEntries(gnodes.map((n) => [n.id, n.href])), [gnodes]);

  const { nodes, edges } = useMemo(() => {
    const spec = gnodes.find((n) => n.type === 'spec');
    const others = gnodes.filter((n) => n.type !== 'spec');
    const cx = 380, cy = 250, r = 200;
    const rfNodes: Node[] = [];
    if (spec) rfNodes.push({ id: spec.id, position: { x: cx, y: cy }, data: { label: trunc(spec.label, 24) }, style: { ...TYPE_STYLE.spec, width: 160 } });
    others.forEach((n, i) => {
      const a = (i / Math.max(others.length, 1)) * Math.PI * 2;
      rfNodes.push({
        id: n.id,
        position: { x: cx + r * Math.cos(a), y: cy + r * Math.sin(a) },
        data: { label: trunc(n.label) },
        style: { ...(TYPE_STYLE[n.type] || {}), width: 150, fontSize: 11 },
      });
    });
    const rfEdges: Edge[] = gedges.map((e, i) => ({
      id: `e${i}`, source: e.source, target: e.target,
      label: e.kind, animated: e.kind === 'implements',
      style: { stroke: '#cbd5e1' }, labelStyle: { fontSize: 9, fill: '#94a3b8' },
    }));
    return { nodes: rfNodes, edges: rfEdges };
  }, [gnodes, gedges]);

  return (
    <div className="h-[440px] rounded-lg border">
      <ReactFlow
        nodes={nodes}
        edges={edges}
        fitView
        proOptions={{ hideAttribution: true }}
        nodesDraggable={false}
        onNodeClick={(_e, node) => {
          const href = hrefById[node.id];
          if (!href) return;
          if (/^https?:\/\//.test(href)) window.open(href, '_blank', 'noopener');
          else window.location.href = href;
        }}
      >
        <Background />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
