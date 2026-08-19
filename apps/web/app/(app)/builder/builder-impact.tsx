'use client';

/**
 * BuilderImpact (atlas #613) — the HUMAN view of a spec's impact graph. #613 exposed the impact-graph
 * as one structured feed for the graph substrate (Semantica); this renders that same feed for people:
 * what's at risk / blocked (headline), recent change events + their blast radius, dependency edges,
 * assumptions to watch, open questions, readiness signals, and change-driven decisions. Read-only —
 * the change/assumption/question workflows live in the Changes tab; this is the at-a-glance risk view.
 */

import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Loader2, AlertTriangle, HelpCircle, GitBranch, Zap, ScrollText, CheckCircle2, Radar, BookOpen } from 'lucide-react';

interface Asm { id: string; ref?: string | null; statement: string; status: string; note?: string | null }
interface Q { id: string; ref?: string | null; question: string; status: string; classification?: string | null }
interface ImpactItem { target_ref?: string; severity?: string; rationale?: string }
interface ChangeEvt { id: string; ref?: string | null; title?: string | null; status: string; source?: string | null;
  impact?: { affected?: ImpactItem[]; summary?: string | null } | null }
interface Decision { id: string; header?: string | null; prompt?: string | null; rationale?: string | null; status?: string | null }
interface Dep { id: string; from_type: string; from_ref?: string | null; to_type: string; to_ref?: string | null; kind: string; note?: string | null }
interface AtRisk { requirement_ref?: string | null; assumption_ref?: string | null; assumption_status?: string }
interface Blocked { requirement_ref?: string | null; question_ref?: string | null; question?: string }
interface Readiness {
  ac?: { met: number; total: number; pct: number | null };
  assumptions?: Record<string, number>;
  open_changes?: number;
  blockers?: number;
}
interface RefTerm { label: string; status: string; term_id: string }
interface ImpactGraph {
  document_id: string; title: string;
  assumptions: Asm[]; open_questions: Q[];
  change_events: ChangeEvt[]; decisions: Decision[]; dependencies: Dep[];
  at_risk_requirements: AtRisk[]; blocked_requirements: Blocked[];
  referenced_terms?: RefTerm[];
  readiness?: Readiness | null;
}

const TERM_CLS: Record<string, string> = {
  verified: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  suggested: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
};
// graph-svc (#625/#626) multi-hop blast radius — downstream reachable set from this doc's node, by type +
// the actual items (id/label/type, capped) so the count drills down to WHICH items (atlas #646).
interface ImpactedItem { id: string; label: string; type: string }
interface GraphImpact { node_id: string; impacted_total: number; by_type: Record<string, number>;
  items?: ImpactedItem[]; items_truncated?: boolean }
interface Freshness { status: string; staleness_secs?: number | null; breached?: boolean }

const SEV_CLS: Record<string, string> = {
  high: 'bg-red-100 text-red-800 dark:bg-red-950/50 dark:text-red-200',
  medium: 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  low: 'bg-muted text-muted-foreground',
};
const ASM_CLS: Record<string, string> = {
  invalidated: 'text-red-700 dark:text-red-300',
  at_risk: 'text-amber-700 dark:text-amber-300',
  unvalidated: 'text-muted-foreground',
  validated: 'text-emerald-700 dark:text-emerald-300',
};

function Ref({ children }: { children: ReactNode }) {
  return <code className="rounded bg-muted px-1 py-0.5 text-[11px] font-medium">{children}</code>;
}
function Stat({ label, value, sub, tone, hint, onClick }:
  { label: string; value: string; sub?: string; tone?: 'warn'; hint?: string; onClick?: () => void }) {
  const cls = `rounded-md border px-2.5 py-1 text-left ${tone === 'warn' ? 'border-amber-300 bg-amber-50 dark:border-amber-900 dark:bg-amber-950/30' : ''} ${onClick ? 'cursor-pointer hover:bg-muted/60' : ''}`;
  const inner = (
    <>
      <div className={`text-sm font-semibold ${tone === 'warn' ? 'text-amber-800 dark:text-amber-200' : ''}`}>
        {value}{sub && <span className="ml-1 text-[10px] font-normal text-muted-foreground">{sub}</span>}
      </div>
      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">{label}</div>
    </>
  );
  return onClick
    ? <button type="button" title={hint} onClick={onClick} className={cls}>{inner}</button>
    : <div title={hint} className={cls}>{inner}</div>;
}
function Section({ icon: Icon, title, tone, children }: { icon: typeof Zap; title: string; tone?: 'warn'; children: ReactNode }) {
  return (
    <div className={`rounded-lg border p-3 ${tone === 'warn' ? 'border-amber-300 bg-amber-50/50 dark:border-amber-900 dark:bg-amber-950/20' : ''}`}>
      <div className="mb-2 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        <Icon className="h-3.5 w-3.5" /> {title}
      </div>
      <ul className="space-y-1.5">{children}</ul>
    </div>
  );
}

export function BuilderImpact({ slug, docId, owner, repo, onNavigate, graphOnly = false }:
  { slug: string; docId?: string; owner?: string; repo?: string; onNavigate?: (tab: string) => void; graphOnly?: boolean }) {
  const [g, setG] = useState<ImpactGraph | null>(null);
  const [loading, setLoading] = useState(false);
  const [graph, setGraph] = useState<GraphImpact | null>(null);   // graph-svc blast radius (fail-open)
  const [fresh, setFresh] = useState<Freshness | null>(null);
  const [showItems, setShowItems] = useState(false);              // blast-radius item drill-down (#646)

  const load = useCallback(async () => {
    if (!slug || !docId) { setG(null); return; }
    setLoading(true);
    try { setG(await apiFetch<ImpactGraph>(`/workspaces/${slug}/documents/${docId}/impact-graph`)); }
    catch { setG(null); }
    finally { setLoading(false); }
  }, [slug, docId]);
  useEffect(() => { load(); }, [load]);

  // graph-svc multi-hop blast radius for this doc's node. The graph is workspace-namespaced, so a
  // repo-less spec addresses the SAME substrate via /workspaces/{slug}/graph — no repo needed (atlas:
  // a spec is a spec). Repo-bound specs keep the repo route. Fail-open: 503/empty → section hidden.
  useEffect(() => {
    if (!docId) { setGraph(null); setFresh(null); return; }
    const base = (owner && repo) ? `/repos/${owner}/${repo}/graph` : (slug ? `/workspaces/${slug}/graph` : null);
    if (!base) { setGraph(null); setFresh(null); return; }
    let cancelled = false;
    apiFetch<Freshness>(`${base}/freshness`).then((f) => { if (!cancelled) setFresh(f); }).catch(() => { if (!cancelled) setFresh(null); });
    apiFetch<GraphImpact>(`${base}/impact?document_id=${docId}&max_depth=6`)
      .then((r) => { if (!cancelled) setGraph(r); })
      .catch(() => { if (!cancelled) setGraph(null); });
    return () => { cancelled = true; };
  }, [owner, repo, slug, docId]);

  if (!docId) return <div className="text-sm text-muted-foreground">Open a spec to see its impact graph.</div>;
  if (loading && !g) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (!g) return <div className="text-sm text-muted-foreground">Couldn&apos;t load the impact graph.</div>;

  const r = g.readiness;
  const atRisk = g.at_risk_requirements || [];
  const blocked = g.blocked_requirements || [];
  const changesWithImpact = (g.change_events || []).filter((c) => (c.impact?.affected?.length || 0) > 0 || c.impact?.summary);
  const deps = g.dependencies || [];
  const riskyAsms = (g.assumptions || []).filter((a) => a.status === 'at_risk' || a.status === 'invalidated');
  const openQs = (g.open_questions || []).filter((q) => q.status === 'open' || q.status === 'unknown' || q.status === 'needs_decision');
  const needsDecision = openQs.filter((q) => q.status === 'needs_decision').length;
  const refTerms = g.referenced_terms || [];
  const toChanges = onNavigate ? () => onNavigate('changes') : undefined;
  const asmAtRisk = (r?.assumptions?.at_risk || 0) + (r?.assumptions?.invalidated || 0);
  const hasGraph = !!(graph && graph.impacted_total > 0);
  const nothing = !atRisk.length && !blocked.length && !changesWithImpact.length && !deps.length && !riskyAsms.length && !openQs.length && !refTerms.length && !hasGraph;

  return (
    <div className="space-y-4 text-sm">
      {!graphOnly && r && (
        <div className="rounded-lg border p-3">
          <div className="mb-2 flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-muted-foreground">
            <CheckCircle2 className="h-3.5 w-3.5" /> Readiness
            <span className="ml-0.5 text-[11px] font-normal normal-case tracking-normal text-muted-foreground">— is this spec ready to build?</span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {r.ac && <Stat label="AC coverage" value={r.ac.pct != null ? `${r.ac.pct}%` : '—'} sub={`${r.ac.met}/${r.ac.total}`}
              hint="Share of this spec's acceptance criteria marked met (met / total)." />}
            <Stat label="Open changes" value={String(r.open_changes ?? 0)} tone={(r.open_changes ?? 0) > 0 ? 'warn' : undefined}
              hint="Change signals captured but not yet resolved. Click to work them in the Changes tab."
              onClick={(r.open_changes ?? 0) > 0 ? toChanges : undefined} />
            <Stat label="Blockers" value={String(r.blockers ?? 0)} tone={(r.blockers ?? 0) > 0 ? 'warn' : undefined}
              hint="Requirements currently blocked — e.g. waiting on an unanswered question. Click to open the Changes tab."
              onClick={(r.blockers ?? 0) > 0 ? toChanges : undefined} />
            <Stat label="Assumptions at risk" value={String(asmAtRisk)} tone={asmAtRisk > 0 ? 'warn' : undefined}
              hint="Assumptions marked at-risk or invalidated that requirements depend on." />
          </div>
        </div>
      )}

      {/* Multi-hop blast radius from the graph substrate (graph-svc) — renders only when the graph is
          configured + has downstream links for this spec's node. Complements the one-hop Postgres edges. */}
      {graph && graph.impacted_total > 0 && (
        <Section icon={Radar} title="Blast radius">
          <li className="-mt-0.5 text-[11px] text-muted-foreground">
            Everything in the knowledge graph that depends on this spec — sections, acceptance criteria,
            tests, issues, PRs. If you change the spec, these may need to change too.
          </li>
          <li className="flex flex-wrap items-baseline gap-1.5">
            <span className="text-base font-semibold">{graph.impacted_total}</span>
            <span className="text-muted-foreground">downstream item{graph.impacted_total === 1 ? '' : 's'} could be affected if this spec changes</span>
            {fresh && fresh.status && fresh.status !== 'ok' && (
              <span className="ml-1 rounded bg-amber-100 px-1 py-0.5 text-[10px] uppercase text-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
                title="The graph hasn't been rebuilt recently, so this count may be stale. Rebuild it from Settings → Knowledge graph.">
                graph {fresh.status === 'never' ? 'not built' : fresh.status}
              </span>
            )}
          </li>
          <li className="flex flex-wrap gap-1.5">
            {Object.entries(graph.by_type).sort((a, b) => b[1] - a[1]).map(([t, n]) => (
              <span key={t} className="rounded bg-muted px-1.5 py-0.5 text-[11px]" title={`${n} downstream ${t} item(s)`}><span className="font-medium">{n}</span> {t}</span>
            ))}
          </li>
          {/* Drill-down (atlas #646): the count is not enough — name the actual items so there's a
              reference/citation, and link the ones with a UI route (Docs → the doc view). */}
          {graph.items && graph.items.length > 0 && (
            <li className="mt-0.5">
              <button type="button" onClick={() => setShowItems((v) => !v)}
                className="text-[11px] font-medium text-primary hover:underline">
                {showItems ? 'Hide' : 'Show'} which item{graph.impacted_total === 1 ? '' : 's'}
              </button>
              {showItems && (
                <ul className="mt-1 space-y-0.5 border-l pl-2">
                  {graph.items.map((it) => {
                    const raw = it.id.slice(it.id.indexOf(':') + 1);   // strip the ws_<id>: namespace
                    const href = it.type === 'Doc' && slug ? `/workspaces/${slug}/docs/${raw}` : null;
                    return (
                      <li key={it.id} className="flex items-baseline gap-1.5 text-[11px]">
                        <span className="rounded bg-muted px-1 py-0.5 text-[10px] text-muted-foreground">{it.type}</span>
                        {href
                          ? <a href={href} className="text-primary hover:underline">{it.label || raw}</a>
                          : <span>{it.label || raw}</span>}
                      </li>
                    );
                  })}
                  {graph.items_truncated && (
                    <li className="text-[11px] text-muted-foreground">
                      …and {graph.impacted_total - graph.items.length} more (showing the first {graph.items.length})
                    </li>
                  )}
                </ul>
              )}
            </li>
          )}
        </Section>
      )}

      {!graphOnly && (atRisk.length > 0 || blocked.length > 0) && (
        <Section icon={AlertTriangle} title="Requirements at risk" tone="warn">
          {atRisk.map((x, i) => (
            <li key={`ar${i}`} className="flex flex-wrap items-center gap-1.5">
              <Ref>{x.requirement_ref || '—'}</Ref>
              <span className="text-muted-foreground">rests on</span>
              <Ref>{x.assumption_ref || 'assumption'}</Ref>
              <span className={`rounded px-1 py-0.5 text-[10px] uppercase ${SEV_CLS[x.assumption_status === 'invalidated' ? 'high' : 'medium']}`}>
                {(x.assumption_status || '').replace(/_/g, ' ')}
              </span>
            </li>
          ))}
          {blocked.map((x, i) => (
            <li key={`bl${i}`} className="flex flex-wrap items-center gap-1.5">
              <Ref>{x.requirement_ref || '—'}</Ref>
              <span className="text-muted-foreground">blocked by</span>
              <Ref>{x.question_ref || 'question'}</Ref>
              {x.question && <span className="min-w-0 flex-1 truncate text-muted-foreground">— {x.question}</span>}
            </li>
          ))}
        </Section>
      )}

      {!graphOnly && changesWithImpact.length > 0 && (
        <Section icon={Zap} title="Change impact">
          {changesWithImpact.map((c) => (
            <li key={c.id} className="space-y-1">
              <div className="flex flex-wrap items-center gap-1.5">
                {c.ref && <Ref>{c.ref}</Ref>}
                <span className="font-medium">{c.title || 'Change'}</span>
                <span className="rounded bg-muted px-1 py-0.5 text-[10px] text-muted-foreground">{c.status}</span>
                {c.source && <span className="text-xs text-muted-foreground">· {c.source}</span>}
              </div>
              {c.impact?.summary && <p className="text-muted-foreground">{c.impact.summary}</p>}
              {(c.impact?.affected || []).map((a, i) => (
                <div key={i} className="ml-3 flex flex-wrap items-center gap-1.5">
                  <span className={`rounded px-1 py-0.5 text-[10px] uppercase ${SEV_CLS[a.severity || 'low'] || SEV_CLS.low}`}>{a.severity}</span>
                  <Ref>{a.target_ref}</Ref>
                  {a.rationale && <span className="min-w-0 flex-1 truncate text-muted-foreground">— {a.rationale}</span>}
                </div>
              ))}
            </li>
          ))}
        </Section>
      )}

      {!graphOnly && deps.length > 0 && (
        <Section icon={GitBranch} title={`Dependencies (${deps.length})`}>
          {deps.map((e) => (
            <li key={e.id} className="flex flex-wrap items-center gap-1.5">
              <Ref>{e.from_ref || e.from_type}</Ref>
              <span className="text-xs text-muted-foreground">{e.kind.replace(/_/g, ' ')}</span>
              <Ref>{e.to_ref || e.to_type}</Ref>
              {e.note && <span className="min-w-0 flex-1 truncate text-xs text-muted-foreground">— {e.note}</span>}
            </li>
          ))}
        </Section>
      )}

      {!graphOnly && riskyAsms.length > 0 && (
        <Section icon={AlertTriangle} title="Assumptions to watch">
          {riskyAsms.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-1.5">
              {a.ref && <Ref>{a.ref}</Ref>}
              <span className="min-w-0 flex-1 truncate">{a.statement}</span>
              <span className={`text-[10px] uppercase ${ASM_CLS[a.status] || ''}`}>{a.status.replace(/_/g, ' ')}</span>
            </li>
          ))}
        </Section>
      )}

      {refTerms.length > 0 && (
        <Section icon={BookOpen} title="Referenced terms">
          {/* Glossary terms this spec references via [[term]] (atlas #643). This spec depends on their
              definitions — if one changes, this spec is affected; a 'suggested' (unverified) one is a risk. */}
          <li className="flex flex-wrap items-center gap-1.5">
            {refTerms.map((t) => (
              <span key={t.term_id} className={`rounded px-1.5 py-0.5 text-[11px] ${TERM_CLS[t.status] || TERM_CLS.suggested}`}
                title={t.status === 'verified' ? 'Verified definition' : 'Definition not yet verified'}>
                {t.label}
              </span>
            ))}
          </li>
        </Section>
      )}

      {!graphOnly && openQs.length > 0 && (
        <Section icon={HelpCircle} title="Open questions">
          {/* Summary only — the full list + add/classify/answer workflow lives in the Changes tab, so
              this at-a-glance view links there instead of duplicating it (atlas #640 follow-up). */}
          <li className="flex flex-wrap items-center gap-2">
            <span>
              <span className="font-semibold">{openQs.length}</span> open
              {needsDecision > 0 && <> · <span className="text-amber-700 dark:text-amber-300">{needsDecision} need{needsDecision === 1 ? 's' : ''} a decision</span></>}
            </span>
            {toChanges && (
              <button type="button" onClick={toChanges} className="text-xs font-medium text-primary hover:underline">
                Manage in Changes →
              </button>
            )}
          </li>
        </Section>
      )}

      {!graphOnly && (g.decisions || []).length > 0 && (
        <Section icon={ScrollText} title="Decisions">
          {g.decisions.map((d) => (
            <li key={d.id} className="space-y-0.5">
              <div className="flex flex-wrap items-center gap-1.5">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-emerald-600" />
                <span className="font-medium">{d.header || d.prompt || 'Decision'}</span>
                {d.status && <span className="rounded bg-muted px-1 py-0.5 text-[10px] text-muted-foreground">{d.status}</span>}
              </div>
              {d.rationale && <p className="ml-5 text-muted-foreground">{d.rationale}</p>}
            </li>
          ))}
        </Section>
      )}

      {!graphOnly && nothing && (
        <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
          No risks, open changes, or dependencies flagged for this spec yet.
        </div>
      )}
    </div>
  );
}
