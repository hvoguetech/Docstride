/** Auto-layout for the ER diagram with dagre; saved positions always win. */
import dagre from '@dagrejs/dagre';
import type { DMSchema } from './parse';

export const NODE_WIDTH = 240;
export const ROW_HEIGHT = 22;
export const HEADER_HEIGHT = 36;

export function nodeHeight(fieldCount: number) {
  return HEADER_HEIGHT + Math.max(1, fieldCount) * ROW_HEIGHT + 8;
}

export function autoLayout(
  schema: DMSchema,
  visibleFieldCount: (entityName: string) => number,
  saved: Record<string, { x: number; y: number }>,
): Record<string, { x: number; y: number }> {
  const g = new dagre.graphlib.Graph();
  // ranksep leaves room between two linked boxes for the relation label ("n : 1  author / posts").
  g.setGraph({ rankdir: 'LR', nodesep: 40, ranksep: 140 });
  g.setDefaultEdgeLabel(() => ({}));
  for (const e of schema.entities) g.setNode(e.name, { width: NODE_WIDTH, height: nodeHeight(visibleFieldCount(e.name)) });
  for (const r of schema.relations) g.setEdge(r.from, r.to);
  dagre.layout(g);
  const out: Record<string, { x: number; y: number }> = {};
  for (const e of schema.entities) {
    if (saved[e.name]) { out[e.name] = saved[e.name]; continue; }
    const n = g.node(e.name);
    out[e.name] = n ? { x: n.x - NODE_WIDTH / 2, y: n.y - n.height / 2 } : { x: 0, y: 0 };
  }
  return out;
}
