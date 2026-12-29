'use client';

// Search & Trace (atlas #393, epic #360) — ONE box, project-wide.
//   • Type a feature/term  → find where it lives: specs · issues · code  (/locate)
//   • Paste #123 / commit / file path → trace it back to the issue + spec section it
//     implements ("why does this exist")  (/reverse-lookup)
// The input shape decides which — no "which box do I use?" confusion.

import { useState, type ReactNode } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import {
  Search, FileText, CircleDot, Code2, GitPullRequest, GitCommit,
  Loader2, CornerDownLeft, ArrowRight,
} from 'lucide-react';
import { issueHref } from '@/lib/issue-key';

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

export interface TraceResult {
  ref: string; kind: string; note: string | null;
  issues: {
    number: number; title: string; state: string;
    specs: { id: string; title: string; sections: { title: string; acs: { ref: string | null; description: string }[] }[] }[];
    prs: { number: number; url: string | null }[];
    commits: { sha: string; url: string | null }[];
  }[];
  code: { path: string; symbol: string | null; snippet: string }[];
}

const KIND_LABEL: Record<string, string> = {
  pr: 'pull request', commit: 'commit', file: 'file', unknown: 'reference',
};

// A #123 / bare number / commit SHA / file path is a reference → trace it.
// Anything else is a search term → locate it.
export function looksLikeRef(s: string): boolean {
  const t = s.trim();
  return /^#?\d+$/.test(t) || /^[0-9a-f]{7,40}$/i.test(t) || /\//.test(t) || /\.[a-z0-9]{1,6}$/i.test(t);
}

function StateBadge({ state }: { state: string }) {
  const closed = /clos|done|merg|complete/i.test(state);
  return (
    <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] uppercase ${closed ? 'bg-muted text-muted-foreground' : 'bg-primary/10 text-primary'}`}>
      {state}
    </span>
  );
}

function Section({ label, count, children }: { label: string; count: number; children: ReactNode }) {
  return (
    <div>
      <div className="mb-1 flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        {label}
        <span className="rounded-full bg-muted px-1.5 py-px text-[10px] font-normal">{count}</span>
      </div>
      <div className="space-y-0.5">{children}</div>
    </div>
  );
}

export function BuilderLocate({ owner, repo }: { owner: string; repo: string }) {
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState<'locate' | 'trace' | null>(null);
  const [ran, setRan] = useState('');
  const [locate, setLocate] = useState<LocateResult | null>(null);
  const [trace, setTrace] = useState<TraceResult | null>(null);

  async function runLocate(term: string) {
    setBusy(true); setMode('locate'); setTrace(null); setRan(term);
    try {
      setLocate(await apiFetch<LocateResult>(`/repos/${owner}/${repo}/locate?q=${encodeURIComponent(term)}`));
    } catch {
      setLocate({ query: term, specs: [], issues: [], code: [] });
    } finally { setBusy(false); }
  }

  async function runTrace(ref: string) {
    setBusy(true); setMode('trace'); setLocate(null); setRan(ref);
    try {
      setTrace(await apiFetch<TraceResult>(`/repos/${owner}/${repo}/reverse-lookup?ref=${encodeURIComponent(ref)}`));
    } catch {
      setTrace({ ref, kind: 'unknown', note: 'Lookup failed.', issues: [], code: [] });
    } finally { setBusy(false); }
  }

  function submit() {
    const s = q.trim();
    if (s.length < 2 || busy) return;
    if (looksLikeRef(s)) runTrace(s); else runLocate(s);
  }

  return (
    <div className="space-y-3">
      {/* One box — auto-routes search vs. trace by what you type */}
      <div>
        <div className="flex items-center gap-2 rounded-lg border px-2.5 focus-within:ring-1 focus-within:ring-ring">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') submit(); }}
            placeholder="Search a feature — or paste #123, a commit, or a file path"
            className="h-10 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
            disabled={busy}
          />
          {busy ? (
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-muted-foreground" />
          ) : (
            <button
              type="button"
              onClick={submit}
              disabled={q.trim().length < 2}
              className="shrink-0 rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-40"
              aria-label="Search"
            >
              <CornerDownLeft className="h-4 w-4" />
            </button>
          )}
        </div>
        <p className="mt-1.5 px-1 text-xs text-muted-foreground">
          Find where something lives across <span className="font-medium text-foreground/70">specs · issues · code</span>,
          or trace a change back to the spec it came from.
        </p>
      </div>

      {mode === 'locate' && locate && <LocateView owner={owner} repo={repo} res={locate} />}
      {mode === 'trace' && trace && (
        <TraceView owner={owner} repo={repo} res={trace} onSearchAsText={() => runLocate(ran)} />
      )}
    </div>
  );
}

function LocateView({ owner, repo, res }: { owner: string; repo: string; res: LocateResult }) {
  const empty = !res.specs.length && !res.issues.length && !res.code.length;
  if (empty) {
    return (
      <div className="rounded-md border border-dashed px-3 py-4 text-sm text-muted-foreground">
        Nothing found for “{res.query}”. Try a different word — or paste a #PR, commit, or file path to trace it.
      </div>
    );
  }
  return (
    <div className="space-y-4">
      {res.specs.length > 0 && (
        <Section label="In specs" count={res.specs.length}>
          {res.specs.map((s) => (
            <Link key={s.id} href={`/${owner}/${repo}/docs/${s.id}`} className="flex gap-2 rounded-md px-2 py-1.5 hover:bg-muted/50">
              <FileText className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 text-sm">
                  <span className="truncate font-medium">{s.title}</span>
                  {s.heading && <span className="min-w-0 truncate text-muted-foreground">› {s.heading}</span>}
                </div>
                {s.snippet && <div className="truncate text-xs text-muted-foreground">{s.snippet}</div>}
              </div>
            </Link>
          ))}
        </Section>
      )}

      {res.issues.length > 0 && (
        <Section label="In issues" count={res.issues.length}>
          {res.issues.map((i) => (
            <div key={i.number} className="rounded-md px-2 py-1.5 hover:bg-muted/50">
              <Link href={issueHref(owner, repo, i.number, i.title)} className="flex items-center gap-2 text-sm">
                <CircleDot className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="shrink-0 font-mono text-xs text-muted-foreground">#{i.number}</span>
                <span className="min-w-0 flex-1 truncate">{i.title}</span>
                <StateBadge state={i.state} />
              </Link>
              {(i.specs.length > 0 || i.prs.length > 0 || i.commits.length > 0) && (
                <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 pl-6 text-xs text-muted-foreground">
                  {i.specs.map((sp) => (
                    <Link key={sp.id} href={`/${owner}/${repo}/docs/${sp.id}`} className="inline-flex items-center gap-1 hover:text-foreground">
                      <FileText className="h-3 w-3" />{sp.title}
                    </Link>
                  ))}
                  {i.prs.map((p) => (
                    p.url
                      ? <a key={p.number} href={p.url} target="_blank" rel="noopener" className="inline-flex items-center gap-1 hover:text-foreground"><GitPullRequest className="h-3 w-3" />PR #{p.number}</a>
                      : <span key={p.number} className="inline-flex items-center gap-1"><GitPullRequest className="h-3 w-3" />PR #{p.number}</span>
                  ))}
                  {i.commits.map((c) => (
                    <span key={c.sha} className="inline-flex items-center gap-1 font-mono"><GitCommit className="h-3 w-3" />{c.sha}</span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </Section>
      )}

      {res.code.length > 0 && (
        <Section label="In code" count={res.code.length}>
          {res.code.map((c, idx) => (
            <div key={`${c.path}-${idx}`} className="flex gap-2 rounded-md px-2 py-1.5 hover:bg-muted/50">
              <Code2 className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1.5 font-mono text-xs">
                  <span className="truncate">{c.path}</span>
                  {c.symbol && <span className="shrink-0 truncate text-muted-foreground">· {c.symbol}</span>}
                </div>
                {c.snippet && <div className="truncate text-[11px] text-muted-foreground">{c.snippet.slice(0, 160)}</div>}
              </div>
            </div>
          ))}
        </Section>
      )}
    </div>
  );
}

export function TraceView({
  owner, repo, res, onSearchAsText,
}: { owner: string; repo: string; res: TraceResult; onSearchAsText: () => void }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-sm">
        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{res.ref}</span>
        <span className="text-muted-foreground">is a {KIND_LABEL[res.kind] ?? 'reference'}</span>
      </div>

      {res.issues.length > 0 ? (
        <div className="space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Implements</div>
          {res.issues.map((i) => (
            <div key={i.number} className="rounded-md border px-2.5 py-2">
              <Link href={issueHref(owner, repo, i.number, i.title)} className="flex items-center gap-2 text-sm">
                <CircleDot className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="shrink-0 font-mono text-xs text-muted-foreground">#{i.number}</span>
                <span className="min-w-0 flex-1 truncate">{i.title}</span>
                <StateBadge state={i.state} />
              </Link>
              {i.specs.length > 0 ? i.specs.map((sp) => (
                <div key={sp.id} className="mt-1.5 pl-6 text-xs">
                  <Link href={`/${owner}/${repo}/docs/${sp.id}`} className="inline-flex items-center gap-1 font-medium hover:underline">
                    <FileText className="h-3 w-3" />{sp.title}
                  </Link>
                  {sp.sections.map((s, si) => (
                    <div key={si} className="mt-0.5 pl-4 text-muted-foreground">
                      › {s.title}
                      {s.acs.length > 0 && <span className="ml-1">— {s.acs.map((a) => a.ref || 'AC').join(', ')}</span>}
                    </div>
                  ))}
                </div>
              )) : (
                <div className="mt-1 pl-6 text-xs text-muted-foreground">No spec section linked yet.</div>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-md border border-dashed px-3 py-3 text-sm text-muted-foreground">
          {res.note || 'No linked issue found for that reference.'}
          <button
            type="button"
            onClick={onSearchAsText}
            className="mt-2 inline-flex items-center gap-1 text-xs text-primary hover:underline"
          >
            Search “{res.ref}” as text instead <ArrowRight className="h-3 w-3" />
          </button>
        </div>
      )}

      {res.code.length > 0 && (
        <div>
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Found in code</div>
          <div className="space-y-0.5">
            {res.code.map((c, idx) => (
              <div key={`${c.path}-${idx}`} className="truncate px-2 font-mono text-xs text-muted-foreground">{c.path}</div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
