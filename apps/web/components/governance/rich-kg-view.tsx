'use client';

/**
 * RichKgView (atlas #666/#669/#670) — the reusable rich-KG surface for a SINGLE folder: load the saved
 * scan, Scan/Re-scan its document subtree, and render a visual graph (typed entities + relations) of the
 * result. Card-less so it embeds anywhere — the Governance panel (with a folder picker), the product page,
 * and a folder's "…" menu (via RichKgDialog). Dependency-free SVG force layout; nothing extra installed.
 * The scan is persisted server-side (one per folder) and shown until an explicit re-scan.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Loader2, Sparkles, ArrowRight, Network, List as ListIcon, RefreshCw, Share2, Search } from 'lucide-react';

interface RichEntity { text: string; label: string; confidence?: number | null }
interface RichRelation { source: string; relation: string; target: string; confidence?: number | null }
interface Scan { folder_id: string; folder_name?: string; entities: RichEntity[]; relations: RichRelation[]; doc_count: number; ran_at: string | null; saved: boolean }

export const DEFAULT_ENTITY_TYPES = 'Product, Feature, Component, Service, System, Actor, Persona, State, Event, Decision, Metric, Integration';
export const DEFAULT_RELATION_TYPES = 'has_state, transitions_to, triggered_by, depends_on, integrates_with, owned_by, part_of, triggers, produces, consumes, related_to';
const parseTypes = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

type Graph = { entities: RichEntity[]; relations: RichRelation[] };
function mergeGraph(a: Graph, b: Graph): Graph {
  const em = new Map<string, RichEntity>();
  for (const e of [...a.entities, ...b.entities]) if (e.text) em.set(`${e.text.toLowerCase()}|${(e.label || '').toLowerCase()}`, e);
  const rm = new Map<string, RichRelation>();
  for (const x of [...a.relations, ...b.relations]) if (x.source && x.target) rm.set(`${x.source.toLowerCase()}|${x.relation.toLowerCase()}|${x.target.toLowerCase()}`, x);
  return { entities: [...em.values()], relations: [...rm.values()] };
}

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
type GNode = { id: string; label: string; type: string };
function computeLayout(nodes: GNode[], links: { source: string; target: string }[], W: number, H: number) {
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

function GraphView({ entities, relations, onNodeClick }: { entities: RichEntity[]; relations: RichRelation[]; onNodeClick?: (label: string) => void }) {
  const W = 860, H = 560;
  const { nodes, links, pos } = useMemo(() => {
    const byId = new Map<string, GNode>();
    for (const e of entities) if (e.text) byId.set(e.text.toLowerCase(), { id: e.text.toLowerCase(), label: e.text, type: e.label });
    const links: { source: string; target: string; relation: string }[] = [];
    for (const r of relations) {
      if (!r.source || !r.target) continue;
      const s = r.source.toLowerCase(), t = r.target.toLowerCase();
      if (!byId.has(s)) byId.set(s, { id: s, label: r.source, type: 'UNKNOWN' });
      if (!byId.has(t)) byId.set(t, { id: t, label: r.target, type: 'UNKNOWN' });
      links.push({ source: s, target: t, relation: r.relation });
    }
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
            <g key={nd.id} onClick={() => onNodeClick?.(nd.label)} className={onNodeClick ? 'cursor-pointer' : ''}>
              <circle cx={p.x} cy={p.y} r={6} fill={fillFor(nd.type)} stroke="#fff" strokeWidth={1.5}>
                <title>{nd.label} ({nd.type}){onNodeClick ? ' — click to expand' : ''}</title>
              </circle>
              <text x={p.x + 9} y={p.y + 3} fontSize={10} className="fill-foreground">{nd.label}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function RichKgView({ wsSlug, folderId, folderName }: { wsSlug: string; folderId: string; folderName?: string }) {
  const base = `/workspaces/${wsSlug}/graph`;
  const [scan, setScan] = useState<Scan | null>(null);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [view, setView] = useState<'graph' | 'list'>('graph');
  const [showSchema, setShowSchema] = useState(false);
  const [entTypes, setEntTypes] = useState(DEFAULT_ENTITY_TYPES);
  const [relTypes, setRelTypes] = useState(DEFAULT_RELATION_TYPES);
  // Nodes/edges pulled in by clicking a node (workspace-wide neighbors, may span other folders) (#671).
  const [extra, setExtra] = useState<{ entities: RichEntity[]; relations: RichRelation[] }>({ entities: [], relations: [] });
  useEffect(() => { setExtra({ entities: [], relations: [] }); }, [folderId]);

  const loadSaved = useCallback(async () => {
    if (!folderId) { setScan(null); return; }
    setLoading(true);
    try {
      const r = await apiFetch<Scan>(`${base}/rich-scan?folder_id=${encodeURIComponent(folderId)}`);
      setScan(r); setUnavailable(false);
    } catch { setScan(null); }
    finally { setLoading(false); }
  }, [base, folderId]);
  useEffect(() => { loadSaved(); }, [loadSaved]);

  const expandNode = async (label: string) => {
    try {
      const r = await apiFetch<{ entities: RichEntity[]; relations: RichRelation[] }>(
        `${base}/rich-neighbors?node=${encodeURIComponent(label)}`);
      setExtra((prev) => {
        const em = new Map<string, RichEntity>();
        for (const e of [...prev.entities, ...(r.entities || [])]) if (e.text) em.set(`${e.text.toLowerCase()}|${(e.label || '').toLowerCase()}`, e);
        const rm = new Map<string, RichRelation>();
        for (const x of [...prev.relations, ...(r.relations || [])]) if (x.source && x.target) rm.set(`${x.source.toLowerCase()}|${x.relation.toLowerCase()}|${x.target.toLowerCase()}`, x);
        return { entities: [...em.values()], relations: [...rm.values()] };
      });
    } catch { /* graph-svc off or node absent — ignore */ }
  };

  // Displayed graph = the saved scan ∪ any expanded neighbors (deduped).
  const merged = useMemo(() => {
    const em = new Map<string, RichEntity>();
    for (const e of [...(scan?.entities || []), ...extra.entities]) if (e.text) em.set(`${e.text.toLowerCase()}|${(e.label || '').toLowerCase()}`, e);
    const rm = new Map<string, RichRelation>();
    for (const x of [...(scan?.relations || []), ...extra.relations]) if (x.source && x.target) rm.set(`${x.source.toLowerCase()}|${x.relation.toLowerCase()}|${x.target.toLowerCase()}`, x);
    return { entities: [...em.values()], relations: [...rm.values()] };
  }, [scan, extra]);

  const runScan = async () => {
    if (!folderId) return;
    setBusy(true);
    try {
      const r = await apiFetch<Scan>(`${base}/rich-scan`, {
        method: 'POST',
        body: JSON.stringify({ folder_id: folderId, entity_types: parseTypes(entTypes), relation_types: parseTypes(relTypes) }),
      });
      setScan(r); setExtra({ entities: [], relations: [] }); setUnavailable(false);
      toast.success(`Scanned ${r.doc_count} doc${r.doc_count === 1 ? '' : 's'} — ${r.entities.length} entities, ${r.relations.length} relations.`);
    } catch (e: any) {
      const msg = String(e?.message || '');
      if (msg.includes('503') || /not configured/i.test(msg)) setUnavailable(true);
      else toast.error(msg || 'Scan failed');
    } finally { setBusy(false); }
  };

  const byType = merged.entities.reduce<Record<string, RichEntity[]>>((acc, e) => {
    const k = (e.label || 'UNKNOWN').toUpperCase(); (acc[k] ||= []).push(e); return acc;
  }, {});
  const hasResult = !!scan && (merged.entities.length > 0 || merged.relations.length > 0);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] text-muted-foreground">
          {scan?.saved && scan.ran_at ? `Scanned ${agoLabel(scan.ran_at)} · ${scan.doc_count} doc${scan.doc_count === 1 ? '' : 's'}` : 'Not scanned yet'}
        </span>
        <button type="button" onClick={() => setShowSchema((s) => !s)}
          className="text-xs text-muted-foreground hover:text-foreground">
          {showSchema ? 'Hide types' : 'Types to extract'}
        </button>
        <Button size="sm" onClick={runScan} disabled={busy || !folderId} className="ml-auto gap-1.5">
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
            <span>{merged.entities.length} entities · {merged.relations.length} relations{extra.entities.length ? ' (expanded)' : ''}</span>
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
            <>
              <GraphView entities={merged.entities} relations={merged.relations} onNodeClick={expandNode} />
              <p className="text-[11px] text-muted-foreground">Tip: click a node to pull in its connections (across folders).</p>
            </>
          ) : (
            <div className="space-y-4">
              <section className="space-y-1.5">
                <h4 className="text-sm font-medium">Relations</h4>
                {merged.relations.length === 0 ? <p className="text-xs text-muted-foreground">None.</p> : (
                  <ul className="space-y-1">
                    {merged.relations.map((r, i) => (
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
        <p className="py-4 text-center text-xs text-muted-foreground">Not scanned yet — hit <strong>Scan folder</strong> to build the graph.</p>
      )}
    </div>
  );
}

interface SearchHit { id: string; label: string; type: string; degree: number }

export function RichKgExplorer({ wsSlug }: { wsSlug: string }) {
  const base = `/workspaces/${wsSlug}/graph`;
  const [q, setQ] = useState('');
  const [results, setResults] = useState<SearchHit[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [seed, setSeed] = useState<string | null>(null);
  const [graph, setGraph] = useState<Graph>({ entities: [], relations: [] });

  const search = async () => {
    if (!q.trim()) return;
    setSearching(true);
    try {
      const r = await apiFetch<{ results: SearchHit[] }>(`${base}/rich-search?q=${encodeURIComponent(q.trim())}`);
      setResults(r.results || []);
    } catch { setResults([]); }
    finally { setSearching(false); }
  };
  const fetchNeighbors = async (label: string): Promise<Graph> => {
    const r = await apiFetch<Graph>(`${base}/rich-neighbors?node=${encodeURIComponent(label)}`);
    return { entities: r.entities || [], relations: r.relations || [] };
  };
  const openNode = async (label: string) => { try { setSeed(label); setGraph(await fetchNeighbors(label)); } catch { /* ignore */ } };
  const expand = async (label: string) => { try { const g = await fetchNeighbors(label); setGraph((p) => mergeGraph(p, g)); } catch { /* ignore */ } };

  return (
    <div className="space-y-3">
      <p className="text-[11px] text-muted-foreground">
        Search any entity across <strong>all</strong> scanned folders, then click nodes to walk its connections.
      </p>
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') search(); }}
            placeholder="Search the graph — e.g. OMS, Billing, a persona…" className="h-9 pl-7 text-sm" />
        </div>
        <Button size="sm" onClick={search} disabled={searching || !q.trim()} className="gap-1.5">
          {searching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />} Search
        </Button>
      </div>

      {results !== null && (
        results.length === 0 ? (
          <p className="text-xs text-muted-foreground">No matches — scan some folders first, or try another term.</p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {results.map((r) => (
              <button key={r.id} type="button" onClick={() => openNode(r.label)}
                className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs hover:border-primary ${seed === r.label ? 'border-primary bg-primary/5' : ''}`}>
                <span className="font-medium">{r.label}</span>
                <span className="rounded px-1 py-0.5 text-[9px] font-medium uppercase text-white" style={{ backgroundColor: fillFor(r.type) }}>{r.type}</span>
                <span className="text-muted-foreground">· {r.degree}</span>
              </button>
            ))}
          </div>
        )
      )}

      {seed && (graph.entities.length ? (
        <>
          <GraphView entities={graph.entities} relations={graph.relations} onNodeClick={expand} />
          <p className="text-[11px] text-muted-foreground">Showing connections around <strong>{seed}</strong> — click any node to expand further.</p>
        </>
      ) : (
        <p className="text-xs text-muted-foreground">No connections found for “{seed}”.</p>
      ))}
    </div>
  );
}

interface DupePair { a: { id: string; label: string }; b: { id: string; label: string }; canonical: string; confidence: number; band?: string }
const BAND_CLS: Record<string, string> = {
  high: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  'needs-review': 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  low: 'bg-muted text-muted-foreground',
};

export function RichKgDedup({ wsSlug }: { wsSlug: string }) {
  const base = `/workspaces/${wsSlug}/graph`;
  const [dupes, setDupes] = useState<DupePair[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [merging, setMerging] = useState<string | null>(null);

  const scan = async () => {
    setBusy(true);
    try { const r = await apiFetch<{ suggestions: DupePair[] }>(`${base}/rich-dedup`); setDupes(r.suggestions || []); }
    catch (e: any) { toast.error(e?.message || 'Scan failed'); setDupes([]); }
    finally { setBusy(false); }
  };
  const merge = async (p: DupePair) => {
    const key = `${p.a.id}|${p.b.id}`;
    const canonIsA = p.a.label.trim().toLowerCase() === p.canonical.trim().toLowerCase();
    const into = canonIsA ? p.a : p.b;
    const from = canonIsA ? p.b : p.a;
    setMerging(key);
    try {
      await apiFetch(`${base}/rich-merge`, { method: 'POST', body: JSON.stringify({ from_id: from.id, into_id: into.id, canonical: p.canonical }) });
      toast.success(`Merged “${from.label}” into “${p.canonical}”.`);
      setDupes((d) => (d || []).filter((x) => `${x.a.id}|${x.b.id}` !== key));
    } catch (e: any) { toast.error(e?.message || 'Merge failed'); }
    finally { setMerging(null); }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] text-muted-foreground">Near-duplicate entities in the rich graph (e.g. OMS ↔ Order Management System). A human confirms each merge.</p>
        <Button size="sm" variant="outline" onClick={scan} disabled={busy} className="shrink-0 gap-1.5">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} {dupes === null ? 'Scan' : 'Re-scan'}
        </Button>
      </div>
      {dupes === null ? (
        <p className="text-xs text-muted-foreground">Scan to find duplicate entities (AI-assisted).</p>
      ) : dupes.length === 0 ? (
        <p className="text-xs text-muted-foreground">No duplicate entities found.</p>
      ) : (
        <ul className="space-y-1.5">
          {dupes.map((p) => {
            const key = `${p.a.id}|${p.b.id}`;
            return (
              <li key={key} className="flex flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                <span className="font-medium">{p.a.label}</span>
                <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                <span className="font-medium">{p.canonical}</span>
                <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${BAND_CLS[p.band || 'low'] || BAND_CLS.low}`}
                  title={`AI confidence ${Math.round(p.confidence * 100)}%`}>{(p.band || 'low').replace('-', ' ')}</span>
                <Button size="sm" variant="outline" className="ml-auto" disabled={merging === key} onClick={() => merge(p)}>
                  {merging === key && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Merge
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export function RichKgDialog({ wsSlug, folderId, folderName, open, onOpenChange }: {
  wsSlug: string; folderId: string | null; folderName?: string; open: boolean; onOpenChange: (o: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Share2 className="h-5 w-5" /> Knowledge graph{folderName ? ` — ${folderName}` : ''}
            <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">beta</span>
          </DialogTitle>
        </DialogHeader>
        {open && folderId
          ? <RichKgView wsSlug={wsSlug} folderId={folderId} folderName={folderName} />
          : <p className="py-6 text-center text-sm text-muted-foreground">No folder to scan.</p>}
      </DialogContent>
    </Dialog>
  );
}
