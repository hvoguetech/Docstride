'use client';

// "Context" tab — a Glean-for-this-spec view of the active spec's neighborhood:
//  • Ask   — a grounded Q&A over the spec + its referenced docs (cited).
//  • List  — referenced docs, backlinks, linked issues (+PRs), sections.
//  • Graph — the same neighborhood as a React Flow diagram (loaded client-only).

import { useEffect, useState, type ComponentType } from 'react';
import dynamic from 'next/dynamic';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { FileText, CircleDot, Loader2, Send, Network, List as ListIcon, Sparkles } from 'lucide-react';
import { BuilderLocate } from './builder-locate';

const ContextGraph = dynamic(() => import('./builder-context-graph'), { ssr: false });

interface Ctx {
  document: { id: string; title: string };
  references: { id: string; title: string }[];
  backlinks: { id: string; title: string }[];
  sections: { id: string; title: string; ac_count: number }[];
  issues: { number: number; title: string; state: string; prs: { number: number; url: string; title: string; state: string }[] }[];
  nodes: { id: string; type: string; label: string; href?: string }[];
  edges: { source: string; target: string; kind: string }[];
}

interface Item { key: string; label: string; href?: string; sub?: string }

function Group({ title, icon: Icon, items }: { title: string; icon: ComponentType<{ className?: string }>; items: Item[] }) {
  if (!items.length) return null;
  return (
    <div>
      <div className="mb-1.5 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />{title}
        <span className="text-muted-foreground/60">· {items.length}</span>
      </div>
      <div className="space-y-1">
        {items.map((it) => {
          const inner = (
            <div className="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm hover:bg-muted/40">
              <span className="min-w-0 flex-1 truncate">{it.label}</span>
              {it.sub && <span className="shrink-0 text-xs text-muted-foreground">{it.sub}</span>}
            </div>
          );
          return it.href ? <Link key={it.key} href={it.href}>{inner}</Link> : <div key={it.key}>{inner}</div>;
        })}
      </div>
    </div>
  );
}

export function BuilderContext({ owner, repo, docId }: { owner: string; repo: string; docId?: string }) {
  const [ctx, setCtx] = useState<Ctx | null>(null);
  const [loading, setLoading] = useState(false);
  const [view, setView] = useState<'list' | 'graph'>('list');
  const [q, setQ] = useState('');
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<{ answer: string; citations: string[] } | null>(null);

  useEffect(() => {
    if (!docId) { setCtx(null); return; }
    setLoading(true); setAnswer(null);
    let cancelled = false;
    apiFetch<Ctx>(`/repos/${owner}/${repo}/documents/${docId}/context`)
      .then((d) => { if (!cancelled) setCtx(d); })
      .catch(() => { if (!cancelled) setCtx(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo, docId]);

  async function ask() {
    if (!q.trim() || !docId || asking) return;
    setAsking(true); setAnswer(null);
    try {
      const res = await apiFetch<{ answer: string; citations: string[] }>(
        `/repos/${owner}/${repo}/documents/${docId}/ask`,
        { method: 'POST', body: JSON.stringify({ question: q }) },
      );
      setAnswer(res);
    } catch (e: any) {
      setAnswer({ answer: e?.message || 'Ask failed', citations: [] });
    } finally { setAsking(false); }
  }

  const empty = !ctx || (!ctx.references.length && !ctx.backlinks.length && !ctx.issues.length && !ctx.sections.length);

  // Below the project-wide Locate, the active spec's own neighborhood (Ask + connections).
  const specBody = !docId ? (
    <div className="text-sm text-muted-foreground">Select or generate a spec to see its neighborhood — related docs, issues, sections, and a grounded Ask.</div>
  ) : (loading && !ctx) ? (
    <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
  ) : !ctx ? (
    <div className="text-sm text-muted-foreground">Couldn&apos;t load context.</div>
  ) : (
    <div className="space-y-4">
      {/* Ask — grounded Q&A */}
      <div className="space-y-2 rounded-lg border p-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 shrink-0 text-primary" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') ask(); }}
            placeholder="Ask about this spec (grounded in it + its references)…"
            className="h-9"
            disabled={asking}
          />
          <Button size="sm" onClick={ask} disabled={asking || !q.trim()}>
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          </Button>
        </div>
        {answer && (
          <div className="rounded-md bg-muted/40 p-2 text-sm">
            <div className="whitespace-pre-wrap">{answer.answer}</div>
            {answer.citations.length > 0 && (
              <div className="mt-1.5 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
                Sources: {answer.citations.map((c) => (
                  <span key={c} className="rounded border bg-background px-1.5 py-0.5">{c}</span>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* View toggle */}
      <div className="flex items-center gap-1">
        <Button size="sm" variant={view === 'list' ? 'secondary' : 'ghost'} onClick={() => setView('list')}>
          <ListIcon className="h-4 w-4 mr-1" />List
        </Button>
        <Button size="sm" variant={view === 'graph' ? 'secondary' : 'ghost'} onClick={() => setView('graph')}>
          <Network className="h-4 w-4 mr-1" />Graph
        </Button>
      </div>

      {empty ? (
        <div className="text-sm text-muted-foreground">
          No connections yet. Reference docs with <span className="font-mono">@</span> in the composer, or link issues to this spec.
        </div>
      ) : view === 'graph' ? (
        <ContextGraph nodes={ctx.nodes} edges={ctx.edges} />
      ) : (
        <div className="space-y-4">
          <Group title="Referenced documents" icon={FileText}
                 items={ctx.references.map((d) => ({ key: d.id, label: d.title, href: `/${owner}/${repo}/docs/${d.id}` }))} />
          <Group title="Referenced by" icon={FileText}
                 items={ctx.backlinks.map((d) => ({ key: d.id, label: d.title, href: `/${owner}/${repo}/docs/${d.id}` }))} />
          <Group title="Linked issues" icon={CircleDot}
                 items={ctx.issues.map((i) => ({
                   key: String(i.number),
                   label: `#${i.number} ${i.title}`,
                   href: `/${owner}/${repo}/issues/${i.number}`,
                   sub: i.prs.length ? i.prs.map((p) => `PR #${p.number}`).join(', ') : undefined,
                 }))} />
          <Group title="Sections" icon={FileText}
                 items={ctx.sections.map((s) => ({ key: s.id, label: s.title, sub: `${s.ac_count} AC` }))} />
        </div>
      )}
    </div>
  );

  return (
    <div className="space-y-5">
      <BuilderLocate owner={owner} repo={repo} />
      <div className="border-t pt-4">{specBody}</div>
    </div>
  );
}
