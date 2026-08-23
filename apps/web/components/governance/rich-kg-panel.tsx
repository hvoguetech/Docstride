'use client';

/**
 * RichKgPanel (atlas #666/#669) — the rich knowledge graph the Semantica KG service extracts: TYPED
 * entities + relations (the term↔term relationships the native glossary lacks). You pick a FOLDER, scan
 * its document subtree, and the result is SAVED (one per folder) and shown as a visual graph until you
 * re-scan. Lives in Governance → Glossary. Dependency-free SVG force layout (no graph lib). 503 → the
 * service isn't enabled.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Loader2, Sparkles, Share2, ArrowRight, Network, List as ListIcon, RefreshCw } from 'lucide-react';

interface WsFolder { id: string; name: string; parent_id?: string | null }
interface RichEntity { text: string; label: string; confidence?: number | null }
interface RichRelation { source: string; relation: string; target: string; confidence?: number | null }
interface Scan { folder_id: string; folder_name?: string; entities: RichEntity[]; relations: RichRelation[]; doc_count: number; ran_at: string | null; saved: boolean }

const DEFAULT_ENTITY_TYPES = 'Product, Feature, Component, Service, System, Actor, Persona, State, Event, Decision, Metric, Integration';
const DEFAULT_RELATION_TYPES = 'has_state, transitions_to, triggered_by, depends_on, integrates_with, owned_by, part_of, triggers, produces, consumes, related_to';
const parseTypes = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

// SVG node fill by entity type (hex — SVG can't use Tailwind classes).
const TYPE_FILL: Record<string, string> = {
  PERSON: '#0284c7', ACTOR: '#0284c7', PERSONA: '#0284c7',
  ORG: '#7c3aed', ORGANIZATION: '#7c3aed',
  PRODUCT: '#059669', FEATURE: '#2563eb', COMPONENT: '#2563eb', SERVICE: '#0d9488', SYSTEM: '#0d9488',
  STATE: '#d97706', STATUS: '#d97706', EVENT: '#db2777', DECISION: '#9333ea', METRIC: '#ca8a04',
  INTEGRATION: '#0891b2',
};
const fillFor = (t: string) => TYPE_FILL[(t || '').toUpperCase()] || '#6b7280';
const agoLabel = (iso: string | null) => {
  if (!iso) return '';
  const then = new Date(iso).getTime(); if (Number.isNaN(then)) return '';
  const s = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (s < 60) return 'just now';
  const m = Math.round(s / 60); if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60); if (h < 24) return `${h}h ago`;
  return new Date(iso).toLocaleDateString();
};

// ── dependency-free force-directed layout (Fruchterman–Reingold-ish, deterministic) ──
type Node = { id: string; label: string; type: string };
function computeLayout(nodes: Node[], links: { source: string; target: string }[], W: number, H: number) {
  const n = nodes.length || 1;
  const R = Math.min(W, H) * 0.36;
  const pos = nodes.map((_, i) => ({ x: W / 2 + Math.cos((2 * Math.PI * i) / n) * R, y: H / 2 + Math.sin((2 * Math.PI * i) / n) * R }));
  const idx = new Map(nodes.map((nd, i) => [nd.id, i]));
  const edges = links.map((l) => [idx.get(l.source), idx.get(l.target)] as [number | undefined, number | undefined])
    .filter(([a, b]) => a !== undefined && b !== undefined) as [number, number][];
  const k = Math.sqrt((W * H) / n) * 0.55;
  const iters = 300;
  for (let it = 0; it < iters; it++) {
    const disp = pos.map(() => ({ x: 0, y: 0 }));
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      const dx = pos[i].x - pos[j].x, dy = pos[i].y - pos[j].y; const d = Math.hypot(dx, dy) || 0.01;
      const f = (k * k) / d, ux = dx / d, uy = dy / d;
      disp[i].x += ux * f; disp[i].y += uy * f; disp[j].x -= ux * f; disp[j].y -= uy * f;
    }
    for (const [a, b] of edges) {
      const dx = pos[a].x - pos[b].x, dy = pos[a].y - pos[b].y; const d = Math.hypot(dx, dy) || 0.01;
      const f = (d * d) / k, ux = dx / d, uy = dy / d;
      disp[a].x -= ux * f; disp[a].y -= uy * f; disp[b].x += ux * f; disp[b].y += uy * f;
    }
    const maxStep = 18 * (1 - it / iters) + 1;
    for (let i = 0; i < n; i++) {
      const dx = disp[i].x, dy = disp[i].y; const d = Math.hypot(dx, dy) || 0.01;
      const step = Math.min(d, maxStep);
      pos[i].x += (dx / d) * step + (W / 2 - pos[i].x) * 0.012;
      pos[i].y += (dy / d) * step + (H / 2 - pos[i].y) * 0.012;
    }
  }
  const xs = pos.map((p) => p.x), ys = pos.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 60;
  const s = Math.min((W - 2 * pad) / Math.max(1, maxX - minX), (H - 2 * pad) / Math.max(1, maxY - minY));
  return pos.map((p) => ({ x: pad + (p.x - minX) * s, y: pad + (p.y - minY) * s }));
}

function GraphView({ entities, relations }: { entities: RichEntity[]; relations: RichRelation[] }) {
  const W = 860, H = 560;
  const { nodes, links, pos } = useMemo(() => {
    const byId = new Map<string, Node>();
    for (const e of entities) if (e.text) byId.set(e.text.toLowerCase(), { id: e.text.toLowerCase(), label: e.text, type: e.label });
    const links: { source: string; target: string; relation: string }[] = [];
    for (const r of relations) {
      if (!r.source || !r.target) continue;
      const s = r.source.toLowerCase(), t = r.target.toLowerCase();
      if (!byId.has(s)) byId.set(s, { id: s, label: r.source, type: 'UNKNOWN' });
      if (!byId.has(t)) byId.set(t, { id: t, label: r.target, type: 'UNKNOWN' });
      links.push({ source: s, target: t, relation: r.relation });
    }
    // Cap for readability: keep the highest-degree nodes.
    let nodes = [...byId.values()];
    if (nodes.length > 70) {
      const deg = new Map<string, number>();
      for (const l of links) { deg.set(l.source, (deg.get(l.source) || 0) + 1); deg.set(l.target, (deg.get(l.target) || 0) + 1); }
      nodes = nodes.sort((a, b) => (deg.get(b.id) || 0) - (deg.get(a.id) || 0)).slice(0, 70);
    }
    const keep = new Set(nodes.map((n) => n.id));
    const flinks = links.filter((l) => keep.has(l.source) && keep.has(l.target));
    return { nodes, links: flinks, pos: computeLayout(nodes, flinks, W, H) };
  }, [entities, relations]);

  const at = new Map(nodes.map((n, i) => [n.id, pos[i]]));
  const showEdgeLabels = links.length <= 50;
  return (
    <div className="overflow-auto rounded-md border bg-background">
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="min-w-full">
        <defs>
          <marker id="rk-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 0 L 10 5 L 0 10 z" fill="#94a3b8" />
          </marker>
        </defs>
        {links.map((l, i) => {
          const a = at.get(l.source), b = at.get(l.target); if (!a || !b) return null;
          const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
          return (
            <g key={i}>
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="#cbd5e1" strokeWidth={1} markerEnd="url(#rk-arrow)" />
              {showEdgeLabels && <text x={mx} y={my - 2} textAnchor="middle" className="fill-muted-foreground" fontSize={8}>{l.relation}</text>}
            </g>
          );
        })}
        {nodes.map((nd, i) => {
          const p = pos[i];
          return (
            <g key={nd.id}>
              <circle cx={p.x} cy={p.y} r={6} fill={fillFor(nd.type)} stroke="#fff" strokeWidth={1.5}>
                <title>{nd.label} ({nd.type})</title>
              </circle>
              <text x={p.x + 9} y={p.y + 3} fontSize={10} className="fill-foreground">{nd.label}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function RichKgPanel({ wsSlug }: { wsSlug?: string }) {
  const base = wsSlug ? `/workspaces/${wsSlug}/graph` : null;
  const [folders, setFolders] = useState<WsFolder[]>([]);
  const [folderId, setFolderId] = useState('');
  const [scan, setScan] = useState<Scan | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [view, setView] = useState<'graph' | 'list'>('graph');
  const [showSchema, setShowSchema] = useState(false);
  const [entTypes, setEntTypes] = useState(DEFAULT_ENTITY_TYPES);
  const [relTypes, setRelTypes] = useState(DEFAULT_RELATION_TYPES);

  // Load the workspace folder list for the picker.
  useEffect(() => {
    if (!wsSlug) return;
    apiFetch<WsFolder[]>(`/workspaces/${wsSlug}/folders`)
      .then((f) => { setFolders(f || []); if (f?.length && !folderId) setFolderId(f[0].id); })
      .catch(() => setFolders([]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wsSlug]);

  const folderLabel = useCallback((f: WsFolder) => {
    const parent = f.parent_id ? folders.find((x) => x.id === f.parent_id) : null;
    return parent ? `${parent.name} / ${f.name}` : f.name;
  }, [folders]);

  // Load the saved scan whenever the folder changes.
  const loadSaved = useCallback(async () => {
    if (!base || !folderId) { setScan(null); return; }
    setLoading(true);
    try {
      const r = await apiFetch<Scan>(`${base}/rich-scan?folder_id=${encodeURIComponent(folderId)}`);
      setScan(r); setUnavailable(false);
    } catch { setScan(null); }
    finally { setLoading(false); }
  }, [base, folderId]);
  useEffect(() => { loadSaved(); }, [loadSaved]);

  const runScan = async () => {
    if (!base || !folderId) return;
    setBusy(true);
    try {
      const r = await apiFetch<Scan>(`${base}/rich-scan`, {
        method: 'POST',
        body: JSON.stringify({ folder_id: folderId, entity_types: parseTypes(entTypes), relation_types: parseTypes(relTypes) }),
      });
      setScan(r); setUnavailable(false);
      toast.success(`Scanned ${r.doc_count} doc${r.doc_count === 1 ? '' : 's'} — ${r.entities.length} entities, ${r.relations.length} relations.`);
    } catch (e: any) {
      const msg = String(e?.message || '');
      if (msg.includes('503') || /not configured/i.test(msg)) setUnavailable(true);
      else toast.error(msg || 'Scan failed');
    } finally { setBusy(false); }
  };

  const byType = (scan?.entities ?? []).reduce<Record<string, RichEntity[]>>((acc, e) => {
    const k = (e.label || 'UNKNOWN').toUpperCase(); (acc[k] ||= []).push(e); return acc;
  }, {});
  const hasResult = !!scan && (scan.entities.length > 0 || scan.relations.length > 0);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Share2 className="h-5 w-5" /> Rich KG
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">beta</span>
        </CardTitle>
        <CardDescription>
          Pick a folder and scan its documents into a visual graph of typed entities &amp; relationships. The
          result is <strong>saved</strong> and shown until you re-scan.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <select value={folderId} onChange={(e) => setFolderId(e.target.value)}
            className="h-9 min-w-56 rounded-md border bg-background px-2 text-sm" aria-label="Folder to scan">
            {folders.length === 0 && <option value="">No folders</option>}
            {folders.map((f) => <option key={f.id} value={f.id}>{folderLabel(f)}</option>)}
          </select>
          <button type="button" onClick={() => setShowSchema((s) => !s)}
            className="text-xs text-muted-foreground hover:text-foreground">
            {showSchema ? 'Hide types' : 'Types to extract'}
          </button>
          <Button size="sm" onClick={runScan} disabled={busy || !base || !folderId} className="ml-auto gap-1.5">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : scan?.saved ? <RefreshCw className="h-4 w-4" /> : <Sparkles className="h-4 w-4" />}
            {busy ? 'Scanning…' : scan?.saved ? 'Re-scan' : 'Scan folder'}
          </Button>
        </div>

        {showSchema && (
          <div className="space-y-2 rounded-md border bg-muted/30 p-2">
            <p className="text-[11px] text-muted-foreground">
              Naming the types you care about makes extraction <strong>enumerate each category</strong> (e.g. every
              state of an order) instead of only the obvious relations. Comma-separated.
            </p>
            <label className="block text-[11px] font-medium text-muted-foreground">Entity types
              <Input value={entTypes} onChange={(e) => setEntTypes(e.target.value)} className="mt-1 h-8 text-xs" /></label>
            <label className="block text-[11px] font-medium text-muted-foreground">Relation types
              <Input value={relTypes} onChange={(e) => setRelTypes(e.target.value)} className="mt-1 h-8 text-xs" /></label>
            <div className="flex justify-end">
              <button type="button" onClick={() => { setEntTypes(DEFAULT_ENTITY_TYPES); setRelTypes(DEFAULT_RELATION_TYPES); }}
                className="text-[11px] text-muted-foreground hover:text-foreground">Reset to defaults</button>
            </div>
          </div>
        )}

        {unavailable && (
          <p className="rounded-md bg-muted/50 p-2 text-xs text-muted-foreground">
            The Semantica KG service isn&apos;t enabled for this environment yet.
          </p>
        )}

        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : hasResult ? (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
              <span>{scan!.doc_count} doc{scan!.doc_count === 1 ? '' : 's'} · {scan!.entities.length} entities · {scan!.relations.length} relations{scan!.ran_at ? ` · scanned ${agoLabel(scan!.ran_at)}` : ''}</span>
              <div className="ml-auto inline-flex overflow-hidden rounded-md border">
                <button type="button" onClick={() => setView('graph')}
                  className={`flex items-center gap-1 px-2 py-1 text-xs ${view === 'graph' ? 'bg-muted text-foreground' : 'text-muted-foreground'}`}>
                  <Network className="h-3.5 w-3.5" /> Graph
                </button>
                <button type="button" onClick={() => setView('list')}
                  className={`flex items-center gap-1 px-2 py-1 text-xs ${view === 'list' ? 'bg-muted text-foreground' : 'text-muted-foreground'}`}>
                  <ListIcon className="h-3.5 w-3.5" /> List
                </button>
              </div>
            </div>

            {view === 'graph' ? (
              <GraphView entities={scan!.entities} relations={scan!.relations} />
            ) : (
              <div className="space-y-4">
                <section className="space-y-1.5">
                  <h4 className="text-sm font-medium">Relations</h4>
                  {scan!.relations.length === 0 ? <p className="text-xs text-muted-foreground">None.</p> : (
                    <ul className="space-y-1">
                      {scan!.relations.map((r, i) => (
                        <li key={i} className="flex flex-wrap items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-sm">
                          <span className="font-medium">{r.source}</span>
                          <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                          <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium">{r.relation}</span>
                          <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                          <span className="font-medium">{r.target}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
                <section className="space-y-1.5">
                  <h4 className="text-sm font-medium">Entities</h4>
                  <div className="space-y-1.5">
                    {Object.entries(byType).sort().map(([type, list]) => (
                      <div key={type} className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded px-1.5 py-0.5 text-[10px] font-medium uppercase text-white" style={{ backgroundColor: fillFor(type) }}>{type}</span>
                        {list.map((e, i) => <span key={i} className="rounded-md border px-1.5 py-0.5 text-xs">{e.text}</span>)}
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            )}
          </div>
        ) : scan && scan.saved ? (
          <p className="py-4 text-center text-xs text-muted-foreground">No entities or relations found in this folder.</p>
        ) : (
          <p className="py-4 text-center text-xs text-muted-foreground">Not scanned yet — pick a folder and hit <strong>Scan folder</strong>.</p>
        )}
      </CardContent>
    </Card>
  );
}
