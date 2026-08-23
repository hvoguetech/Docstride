'use client';

/**
 * RichKgPanel (atlas #666, beta) — a READ-ONLY preview of the richer knowledge graph the Semantica KG
 * service extracts: TYPED entities + TYPED relations (the term↔term relations the native glossary lacks).
 * On-demand and stateless — it calls POST /workspaces/{slug}/graph/rich-extract and renders the result;
 * NOTHING is stored yet. Lives in Governance → Glossary, alongside the native GlossaryQualityPanel, so
 * you can eyeball extraction quality before we commit to persistence. 503 → the service isn't enabled.
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Loader2, Sparkles, Share2, ArrowRight } from 'lucide-react';

interface RichEntity { text: string; label: string; confidence?: number | null }
interface RichRelation { source: string; relation: string; target: string; confidence?: number | null }
interface RichResult { entities: RichEntity[]; relations: RichRelation[]; docs_scanned: number }

// Static class map (never interpolate Tailwind — the standalone build purges dynamic classes).
const TYPE_CLS: Record<string, string> = {
  PERSON: 'bg-sky-100 text-sky-800 dark:bg-sky-950/50 dark:text-sky-200',
  ORG: 'bg-violet-100 text-violet-800 dark:bg-violet-950/50 dark:text-violet-200',
  ORGANIZATION: 'bg-violet-100 text-violet-800 dark:bg-violet-950/50 dark:text-violet-200',
  PRODUCT: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  LOCATION: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  DATE: 'bg-muted text-muted-foreground',
};
function typeCls(t: string) { return TYPE_CLS[(t || '').toUpperCase()] || 'bg-muted text-muted-foreground'; }
function pct(c?: number | null) { return typeof c === 'number' ? `${Math.round(c * 100)}%` : ''; }

// Default product/PRD ontology — naming the types makes the LLM enumerate each category exhaustively
// (e.g. every state of an order). Editable below; kept in sync with the API default.
const DEFAULT_ENTITY_TYPES = 'Product, Feature, Component, Service, System, Actor, Persona, State, Event, Decision, Metric, Integration';
const DEFAULT_RELATION_TYPES = 'has_state, transitions_to, triggered_by, depends_on, integrates_with, owned_by, part_of, triggers, produces, consumes, related_to';
const parseTypes = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean);

export function RichKgPanel({ wsSlug }: { wsSlug?: string }) {
  const base = wsSlug ? `/workspaces/${wsSlug}/graph` : null;
  const [text, setText] = useState('');
  const [limit, setLimit] = useState(5);
  const [busy, setBusy] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [result, setResult] = useState<RichResult | null>(null);
  const [showSchema, setShowSchema] = useState(false);
  const [entTypes, setEntTypes] = useState(DEFAULT_ENTITY_TYPES);
  const [relTypes, setRelTypes] = useState(DEFAULT_RELATION_TYPES);

  const run = async () => {
    if (!base) return;
    setBusy(true); setResult(null);
    try {
      const body: Record<string, unknown> = text.trim() ? { text: text.trim() } : { limit };
      body.entity_types = parseTypes(entTypes);
      body.relation_types = parseTypes(relTypes);
      const r = await apiFetch<RichResult>(`${base}/rich-extract`, { method: 'POST', body: JSON.stringify(body) });
      setResult(r); setUnavailable(false);
    } catch (e: any) {
      const msg = String(e?.message || '');
      if (msg.includes('503') || /not configured/i.test(msg)) setUnavailable(true);
      else toast.error(msg || 'Extraction failed');
    } finally { setBusy(false); }
  };

  // Group entities by type for a tidy display.
  const byType = (result?.entities ?? []).reduce<Record<string, RichEntity[]>>((acc, e) => {
    const k = (e.label || 'UNKNOWN').toUpperCase();
    (acc[k] ||= []).push(e); return acc;
  }, {});

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Share2 className="h-5 w-5" /> Rich KG
          <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200">beta</span>
        </CardTitle>
        <CardDescription>
          Typed entities &amp; relations extracted on-demand from your documents (the term↔term relationships the
          glossary above doesn&apos;t capture). Read-only preview — <strong>nothing is stored yet</strong>.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={3}
          placeholder="Paste text to analyze — or leave blank to scan this workspace's documents." className="text-sm" />
        <div className="flex flex-wrap items-center gap-2">
          {!text.trim() && (
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              Docs to scan
              <Input type="number" min={1} max={20} value={limit}
                onChange={(e) => setLimit(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                className="h-8 w-16 text-sm" />
            </label>
          )}
          <button type="button" onClick={() => setShowSchema((s) => !s)}
            className="text-xs text-muted-foreground hover:text-foreground">
            {showSchema ? 'Hide types' : 'Types to extract'}
          </button>
          <Button size="sm" onClick={run} disabled={busy || !base} className="ml-auto gap-1.5">
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />}
            {text.trim() ? 'Extract from text' : 'Scan documents'}
          </Button>
        </div>

        {showSchema && (
          <div className="space-y-2 rounded-md border bg-muted/30 p-2">
            <p className="text-[11px] text-muted-foreground">
              Naming the types you care about makes extraction <strong>enumerate each category</strong> (e.g. every
              state of an order) instead of only the obvious relations. Comma-separated.
            </p>
            <label className="block text-[11px] font-medium text-muted-foreground">Entity types
              <Input value={entTypes} onChange={(e) => setEntTypes(e.target.value)} className="mt-1 h-8 text-xs" />
            </label>
            <label className="block text-[11px] font-medium text-muted-foreground">Relation types
              <Input value={relTypes} onChange={(e) => setRelTypes(e.target.value)} className="mt-1 h-8 text-xs" />
            </label>
            <div className="flex justify-end">
              <button type="button"
                onClick={() => { setEntTypes(DEFAULT_ENTITY_TYPES); setRelTypes(DEFAULT_RELATION_TYPES); }}
                className="text-[11px] text-muted-foreground hover:text-foreground">Reset to defaults</button>
            </div>
          </div>
        )}

        {unavailable && (
          <p className="rounded-md bg-muted/50 p-2 text-xs text-muted-foreground">
            The Semantica KG service isn&apos;t enabled for this environment yet.
          </p>
        )}

        {result && (
          <div className="space-y-4 border-t pt-3">
            <p className="text-[11px] text-muted-foreground">
              {result.docs_scanned} source{result.docs_scanned === 1 ? '' : 's'} · {result.entities.length} entities · {result.relations.length} relations
            </p>

            {/* Relations — the headline value */}
            <section className="space-y-1.5">
              <h4 className="text-sm font-medium">Relations</h4>
              {result.relations.length === 0 ? (
                <p className="text-xs text-muted-foreground">No relations found.</p>
              ) : (
                <ul className="space-y-1">
                  {result.relations.map((r, i) => (
                    <li key={i} className="flex flex-wrap items-center gap-1.5 rounded-md border px-2.5 py-1.5 text-sm">
                      <span className="font-medium">{r.source}</span>
                      <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] font-medium">{r.relation}</span>
                      <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="font-medium">{r.target}</span>
                      {typeof r.confidence === 'number' && (
                        <span className="ml-auto text-[10px] text-muted-foreground">{pct(r.confidence)}</span>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Entities grouped by type */}
            <section className="space-y-1.5">
              <h4 className="text-sm font-medium">Entities</h4>
              {result.entities.length === 0 ? (
                <p className="text-xs text-muted-foreground">No entities found.</p>
              ) : (
                <div className="space-y-1.5">
                  {Object.entries(byType).sort().map(([type, list]) => (
                    <div key={type} className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${typeCls(type)}`}>{type}</span>
                      {list.map((e, i) => (
                        <span key={i} className="rounded-md border px-1.5 py-0.5 text-xs" title={pct(e.confidence)}>{e.text}</span>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
