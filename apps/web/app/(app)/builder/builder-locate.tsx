'use client';

// Locate (atlas #394/#395) — one query fanned across the project and stitched: where a
// functionality is DEFINED (specs), TRACKED (issues → their specs + PRs + commits), and
// IMPLEMENTED (code). Project-wide (owner/repo), independent of the active spec.

import { useState, type ComponentType, type ReactNode } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Search, FileText, CircleDot, Code2, GitPullRequest, GitCommit, Loader2 } from 'lucide-react';

interface LocateResult {
  query: string;
  specs: { id: string; title: string; heading: string | null; snippet: string }[];
  issues: {
    number: number; title: string; state: string;
    specs: { id: string; title: string }[];
    prs: { number: number; url: string | null; state: string }[];
    commits: { sha: string; url: string | null }[];
  }[];
  code: { path: string; symbol: string | null; language: string | null; snippet: string }[];
}

interface TraceResult {
  ref: string; kind: string; note: string | null;
  issues: {
    number: number; title: string; state: string;
    specs: { id: string; title: string; sections: { title: string; acs: { ref: string | null; description: string }[] }[] }[];
    prs: { number: number; url: string | null }[];
    commits: { sha: string; url: string | null }[];
  }[];
  code: { path: string; symbol: string | null; snippet: string }[];
}

function Lane({ title, icon: Icon, children }: { title: string; icon: ComponentType<{ className?: string }>; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3.5 w-3.5" />{title}
      </div>
      <div className="space-y-1">{children}</div>
    </div>
  );
}

export function BuilderLocate({ owner, repo }: { owner: string; repo: string }) {
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<LocateResult | null>(null);
  const [trace, setTrace] = useState('');
  const [tracing, setTracing] = useState(false);
  const [traceRes, setTraceRes] = useState<TraceResult | null>(null);

  async function run() {
    if (q.trim().length < 2 || busy) return;
    setBusy(true);
    try {
      const r = await apiFetch<LocateResult>(`/repos/${owner}/${repo}/locate?q=${encodeURIComponent(q.trim())}`);
      setRes(r);
    } catch {
      setRes({ query: q, specs: [], issues: [], code: [] });
    } finally { setBusy(false); }
  }

  async function doTrace() {
    if (!trace.trim() || tracing) return;
    setTracing(true); setTraceRes(null);
    try {
      const r = await apiFetch<TraceResult>(`/repos/${owner}/${repo}/reverse-lookup?ref=${encodeURIComponent(trace.trim())}`);
      setTraceRes(r);
    } catch {
      setTraceRes({ ref: trace, kind: 'unknown', note: 'Lookup failed', issues: [], code: [] });
    } finally { setTracing(false); }
  }

  const empty = res && !res.specs.length && !res.issues.length && !res.code.length;

  return (
   <div className="space-y-3">
    <div className="space-y-3 rounded-lg border p-3">
      <div className="flex items-center gap-2">
        <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
        <Input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') run(); }}
          placeholder="Locate a functionality across specs · issues · code…"
          className="h-9"
          disabled={busy}
        />
        <Button size="sm" onClick={run} disabled={busy || q.trim().length < 2}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Locate'}
        </Button>
      </div>

      {res && (empty ? (
        <div className="text-sm text-muted-foreground">Nothing found for “{res.query}”.</div>
      ) : (
        <div className="space-y-3 text-sm">
          {res.specs.length > 0 && (
            <Lane title="Defined in specs" icon={FileText}>
              {res.specs.map((s) => (
                <Link key={s.id} href={`/${owner}/${repo}/docs/${s.id}`} className="block rounded-md border px-2.5 py-1.5 hover:bg-muted/40">
                  <div className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate font-medium">{s.title}</span>
                    {s.heading && <span className="shrink-0 truncate text-xs text-muted-foreground">› {s.heading}</span>}
                  </div>
                  {s.snippet && <div className="mt-0.5 truncate text-xs text-muted-foreground">{s.snippet}</div>}
                </Link>
              ))}
            </Lane>
          )}

          {res.issues.length > 0 && (
            <Lane title="Tracked by issues" icon={CircleDot}>
              {res.issues.map((i) => (
                <div key={i.number} className="rounded-md border px-2.5 py-1.5">
                  <Link href={`/${owner}/${repo}/issues/${i.number}`} className="flex items-center gap-2 hover:underline">
                    <span className="font-medium">#{i.number}</span>
                    <span className="min-w-0 flex-1 truncate">{i.title}</span>
                    <span className="shrink-0 text-[10px] uppercase text-muted-foreground">{i.state}</span>
                  </Link>
                  {(i.specs.length > 0 || i.prs.length > 0 || i.commits.length > 0) && (
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted-foreground">
                      {i.specs.map((sp) => (
                        <Link key={sp.id} href={`/${owner}/${repo}/docs/${sp.id}`} className="hover:underline">
                          <FileText className="mr-0.5 inline h-3 w-3" />{sp.title}
                        </Link>
                      ))}
                      {i.prs.map((p) => (
                        p.url
                          ? <a key={p.number} href={p.url} target="_blank" rel="noopener" className="hover:underline"><GitPullRequest className="mr-0.5 inline h-3 w-3" />PR #{p.number}</a>
                          : <span key={p.number}><GitPullRequest className="mr-0.5 inline h-3 w-3" />PR #{p.number}</span>
                      ))}
                      {i.commits.map((c) => (
                        <span key={c.sha} className="font-mono"><GitCommit className="mr-0.5 inline h-3 w-3" />{c.sha}</span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </Lane>
          )}

          {res.code.length > 0 && (
            <Lane title="Implemented in code" icon={Code2}>
              {res.code.map((c, idx) => (
                <div key={`${c.path}-${idx}`} className="rounded-md border px-2.5 py-1.5">
                  <div className="flex items-center gap-2 font-mono text-xs">
                    <span className="min-w-0 flex-1 truncate">{c.path}</span>
                    {c.symbol && <span className="shrink-0 truncate text-muted-foreground">· {c.symbol}</span>}
                  </div>
                  {c.snippet && <div className="mt-0.5 truncate text-[11px] text-muted-foreground">{c.snippet.slice(0, 160)}</div>}
                </div>
              ))}
            </Lane>
          )}
        </div>
      ))}
    </div>

    {/* Reverse lookup — a PR#/commit/file → its owning issue + spec section + ACs */}
    <div className="space-y-3 rounded-lg border p-3">
      <div className="flex items-center gap-2">
        <GitCommit className="h-4 w-4 shrink-0 text-muted-foreground" />
        <Input
          value={trace}
          onChange={(e) => setTrace(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') doTrace(); }}
          placeholder="Trace a PR # / commit / file → its spec & issue…"
          className="h-9"
          disabled={tracing}
        />
        <Button size="sm" variant="outline" onClick={doTrace} disabled={tracing || !trace.trim()}>
          {tracing ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Trace'}
        </Button>
      </div>
      {traceRes && (
        <div className="space-y-2 text-sm">
          {traceRes.note && <div className="text-xs text-muted-foreground">{traceRes.note}</div>}
          {traceRes.issues.map((i) => (
            <div key={i.number} className="rounded-md border px-2.5 py-1.5">
              <Link href={`/${owner}/${repo}/issues/${i.number}`} className="flex items-center gap-2 hover:underline">
                <CircleDot className="h-3.5 w-3.5 shrink-0" />
                <span className="font-medium">#{i.number}</span>
                <span className="min-w-0 flex-1 truncate">{i.title}</span>
                <span className="shrink-0 text-[10px] uppercase text-muted-foreground">{i.state}</span>
              </Link>
              {i.specs.map((sp) => (
                <div key={sp.id} className="mt-1 pl-5 text-xs">
                  <Link href={`/${owner}/${repo}/docs/${sp.id}`} className="text-muted-foreground hover:underline">
                    <FileText className="mr-0.5 inline h-3 w-3" />{sp.title}
                  </Link>
                  {sp.sections.map((s, si) => (
                    <div key={si} className="pl-4 text-muted-foreground">
                      › {s.title}{s.acs.length ? ` — ${s.acs.map((a) => a.ref || 'AC').join(', ')}` : ''}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ))}
          {traceRes.code.map((c, idx) => (
            <div key={`${c.path}-${idx}`} className="truncate font-mono text-xs text-muted-foreground">{c.path}</div>
          ))}
        </div>
      )}
    </div>
   </div>
  );
}
