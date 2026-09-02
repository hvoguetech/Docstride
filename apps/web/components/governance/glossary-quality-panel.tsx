'use client';

/**
 * GlossaryQualityPanel (atlas #640, part of #629) — the human surface for the knowledge-graph glossary
 * quality tools shipped in #636/#637/#639. Lives in workspace Settings next to the #635 "Knowledge graph"
 * card (owner-only). Detection is AI-backed + on-demand (Scan buttons); a HUMAN approves every merge —
 * "Propose merge" only files a governance proposal, it does not apply anything.
 *
 * Endpoints (all repo-scoped → the repo's workspace graph namespace):
 *   GET  /repos/{o}/{r}/graph/dedup        near-duplicate terms  (#636)
 *   POST /repos/{o}/{r}/graph/dedup/merge  file a dedup_merge proposal (#637)
 *   GET  /repos/{o}/{r}/graph/conflicts    divergently-defined terms (#639)
 *   GET  /repos/{o}/{r}/graph/aliases      applied merges (#637)
 *   DELETE /repos/{o}/{r}/graph/aliases/{id}  un-merge (human-only)
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Loader2, GitMerge, AlertTriangle, Combine, ArrowRight, Trash2, CheckCircle2, BookOpen, Link2, Pencil, ListTree, Ban, Search, RotateCcw, EyeOff, Plus, Sparkles } from 'lucide-react';

interface RepoOpt { id: string; name: string; owner?: { username: string } | null }
interface TermRef { id: string; label: string; docs: number }
interface DedupPair { a: TermRef; b: TermRef; canonical: string; confidence: number; band?: string; shared_docs: number }
interface ConflictItem { term_id: string; label: string; confidence: number; band?: string; summary?: string;
  definitions: { doc: string; snippet: string; document_id?: string; doc_title?: string }[] }
interface Alias { alias_term_id: string; canonical_term_id: string; alias_label: string; canonical_label: string;
  reason?: string | null; created_at?: string | null }
interface Resolution { term_id: string; label: string; canonical_definition: string;
  reason?: string | null; created_at?: string | null }
interface TermDef { term_id: string; label: string; definition: string; status: string }
interface AllTerm { term_id: string; label: string; doc_count: number; status: string; has_definition: boolean }
interface Blocked { term_id: string; label: string; mode?: string; reason?: string | null; created_at?: string | null }

const STATUS_CLS: Record<string, string> = {
  verified: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  suggested: 'bg-muted text-muted-foreground',
  extracted: 'bg-sky-100 text-sky-800 dark:bg-sky-950/50 dark:text-sky-200',
};

// Static class map (never interpolate Tailwind fragments — standalone build purges dynamic classes).
const BAND_CLS: Record<string, string> = {
  high: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200',
  'needs-review': 'bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-200',
  low: 'bg-muted text-muted-foreground',
};
function BandChip({ band, confidence }: { band?: string; confidence: number }) {
  const b = band || 'low';
  return (
    <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${BAND_CLS[b] || BAND_CLS.low}`}
      title={`AI confidence ${(confidence * 100).toFixed(0)}%`}>{b.replace('-', ' ')}</span>
  );
}

function agoLabel(iso: string | null | undefined): string {
  if (!iso) return '';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const secs = Math.max(0, Math.round((Date.now() - then) / 1000));
  if (secs < 60) return 'just now';
  const mins = Math.round(secs / 60); if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60); if (hrs < 24) return `${hrs}h ago`;
  const days = Math.round(hrs / 24); if (days < 7) return `${days}d ago`;
  return new Date(iso).toLocaleDateString();
}

type LastRun = { ran_at: string | null; ran_by_username: string | null };

type SubTab = 'terms' | 'cleanup' | 'activity';

export function GlossaryQualityPanel({ wsSlug }: { wsSlug?: string }) {
  // Workspace-first (atlas #644): every glossary op addresses the workspace directly — no repo selector.
  const wsBase = wsSlug ? `/workspaces/${wsSlug}/graph` : null;
  const base = wsBase;
  // Sub-navigation so the 7 sections aren't one scrolling wall (atlas #692): Terms (author + browse),
  // Cleanup (duplicates + conflicts), Activity (applied merges / resolved / removed).
  const [sub, setSub] = useState<SubTab>('terms');
  const [showDefForm, setShowDefForm] = useState(false);

  // Applied merges — cheap (Postgres), auto-load.
  const [aliases, setAliases] = useState<Alias[] | null>(null);
  const loadAliases = useCallback(async () => {
    if (!base) { setAliases(null); return; }
    try { const r = await apiFetch<{ aliases: Alias[] }>(`${base}/aliases`); setAliases(r.aliases || []); }
    catch { setAliases([]); }
  }, [base]);
  useEffect(() => { loadAliases(); }, [loadAliases]);

  // Duplicate terms — AI-backed. The last run is persisted (server-side), so it loads instantly on
  // mount and re-scan is explicit.
  const [dupes, setDupes] = useState<DedupPair[] | null>(null);
  const [lastDedupAt, setLastDedupAt] = useState<LastRun | null>(null);
  const [dupeBusy, setDupeBusy] = useState(false);
  const [proposing, setProposing] = useState<string | null>(null);
  const [proposed, setProposed] = useState<Set<string>>(new Set());
  // Lazily-fetched "which docs mention both terms" evidence, per pair key (atlas #684).
  const [sharedDocs, setSharedDocs] = useState<Record<string, { document_id: string; title: string }[]>>({});
  const [sharedBusy, setSharedBusy] = useState<string | null>(null);
  const toggleSharedDocs = async (p: DedupPair) => {
    if (!base) return;
    const key = `${p.a.id}|${p.b.id}`;
    if (sharedDocs[key]) { setSharedDocs((m) => { const n = { ...m }; delete n[key]; return n; }); return; }  // collapse
    setSharedBusy(key);
    try {
      const r = await apiFetch<{ docs: { document_id: string; title: string }[] }>(
        `${base}/dedup/shared-docs?a=${encodeURIComponent(p.a.id)}&b=${encodeURIComponent(p.b.id)}`);
      setSharedDocs((m) => ({ ...m, [key]: r.docs || [] }));
    } catch (e: any) { toast.error(e?.message || 'Could not load shared docs'); }
    finally { setSharedBusy(null); }
  };
  const scanDupes = async () => {
    if (!base) return;
    setDupeBusy(true);
    try {
      const r = await apiFetch<{ suggestions: DedupPair[] }>(`${base}/dedup?min_docs=2&limit=50`);
      setDupes(r.suggestions || []);
      setLastDedupAt({ ran_at: new Date().toISOString(), ran_by_username: null });
    }
    catch (e: any) { toast.error(e?.message || 'Duplicate scan failed'); setDupes([]); }
    finally { setDupeBusy(false); }
  };
  const proposeMerge = async (p: DedupPair) => {
    if (!base) return;
    const key = `${p.a.id}|${p.b.id}`;
    // Survivor = the term whose label is the canonical; the other folds into it.
    const canonIsA = p.a.label.trim().toLowerCase() === p.canonical.trim().toLowerCase();
    const into = canonIsA ? p.a : p.b;
    const from = canonIsA ? p.b : p.a;
    setProposing(key);
    try {
      await apiFetch(`${base}/dedup/merge`, {
        method: 'POST',
        body: JSON.stringify({ from_id: from.id, into_id: into.id, canonical: p.canonical,
          from_label: from.label, into_label: into.label }),
      });
      setProposed((s) => new Set(s).add(key));
      toast.success('Merge proposed — approve it in Governance → Proposals to apply.');
    } catch (e: any) { toast.error(e?.message || 'Propose failed'); }
    finally { setProposing(null); }
  };

  // Conflicting definitions — AI-backed. Last run persisted server-side (loads on mount).
  const [conflicts, setConflicts] = useState<ConflictItem[] | null>(null);
  const [lastConflictAt, setLastConflictAt] = useState<LastRun | null>(null);
  const [confBusy, setConfBusy] = useState(false);
  const scanConflicts = async () => {
    if (!base) return;
    setConfBusy(true);
    try {
      const r = await apiFetch<{ conflicts: ConflictItem[] }>(`${base}/conflicts?min_docs=2&limit=50`);
      setConflicts(r.conflicts || []);
      setLastConflictAt({ ran_at: new Date().toISOString(), ran_by_username: null });
    }
    catch (e: any) { toast.error(e?.message || 'Conflict scan failed'); setConflicts([]); }
    finally { setConfBusy(false); }
  };

  // Load the persisted last runs so the panel shows results instantly, no recompute (atlas).
  useEffect(() => {
    if (!base) return;
    let cancelled = false;
    apiFetch<{ ran_at: string | null; ran_by_username: string | null; result: { suggestions?: DedupPair[] } | null }>(`${base}/dedup/last`)
      .then((r) => { if (cancelled) return; if (r.result?.suggestions) setDupes(r.result.suggestions); if (r.ran_at) setLastDedupAt({ ran_at: r.ran_at, ran_by_username: r.ran_by_username }); })
      .catch(() => {});
    apiFetch<{ ran_at: string | null; ran_by_username: string | null; result: { conflicts?: ConflictItem[] } | null }>(`${base}/conflicts/last`)
      .then((r) => { if (cancelled) return; if (r.result?.conflicts) setConflicts(r.result.conflicts); if (r.ran_at) setLastConflictAt({ ran_at: r.ran_at, ran_by_username: r.ran_by_username }); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [base]);

  const unmerge = async (a: Alias) => {
    if (!base) return;
    try {
      await apiFetch(`${base}/aliases/${encodeURIComponent(a.alias_term_id)}`, { method: 'DELETE' });
      toast.success('Merge undone — the terms re-split on the next reindex.');
      loadAliases();
    } catch (e: any) { toast.error(e?.message || 'Un-merge failed'); }
  };

  // Resolved conflicts — cheap (Postgres), auto-load.
  const [resolutions, setResolutions] = useState<Resolution[] | null>(null);
  const loadResolutions = useCallback(async () => {
    if (!base) { setResolutions(null); return; }
    try { const r = await apiFetch<{ resolutions: Resolution[] }>(`${base}/conflicts/resolutions`); setResolutions(r.resolutions || []); }
    catch { setResolutions([]); }
  }, [base]);
  useEffect(() => { loadResolutions(); }, [loadResolutions]);

  const [resolvingTerm, setResolvingTerm] = useState<string | null>(null);
  const [defText, setDefText] = useState('');
  const [savingResolve, setSavingResolve] = useState(false);
  const [resolvedProposed, setResolvedProposed] = useState<Set<string>>(new Set());
  const submitResolve = async (c: ConflictItem) => {
    if (!base || !defText.trim()) return;
    setSavingResolve(true);
    try {
      await apiFetch(`${base}/conflicts/resolve`, {
        method: 'POST',
        body: JSON.stringify({ term_id: c.term_id, label: c.label, canonical_definition: defText.trim() }),
      });
      setResolvedProposed((s) => new Set(s).add(c.term_id));
      setResolvingTerm(null); setDefText('');
      toast.success('Resolution proposed — approve it in Governance → Proposals to apply.');
    } catch (e: any) { toast.error(e?.message || 'Resolve failed'); }
    finally { setSavingResolve(false); }
  };
  const unresolve = async (termId: string) => {
    if (!base) return;
    try {
      await apiFetch(`${base}/conflicts/resolutions/${encodeURIComponent(termId)}`, { method: 'DELETE' });
      toast.success('Resolution removed — the term can be flagged again.');
      loadResolutions();
    } catch (e: any) { toast.error(e?.message || 'Un-resolve failed'); }
  };

  // Authored term definitions (atlas #642) — workspace-scoped; write once, referenced from PRDs via [[term]].
  const [defs, setDefs] = useState<TermDef[] | null>(null);
  const loadDefs = useCallback(async () => {
    if (!wsBase) { setDefs(null); return; }
    try { const r = await apiFetch<{ terms: TermDef[] }>(`${wsBase}/terms`); setDefs(r.terms || []); }
    catch { setDefs([]); }
  }, [wsBase]);
  useEffect(() => { loadDefs(); }, [loadDefs]);

  const [defLabel, setDefLabel] = useState('');
  const [defBody, setDefBody] = useState('');
  const [savingDef, setSavingDef] = useState(false);
  const saveDef = async () => {
    if (!wsBase || !defLabel.trim() || !defBody.trim()) return;
    setSavingDef(true);
    try {
      await apiFetch(`${wsBase}/terms/define`, {
        method: 'POST', body: JSON.stringify({ label: defLabel.trim(), definition: defBody.trim() }),
      });
      setDefLabel(''); setDefBody('');
      toast.success('Definition saved — reference it in a PRD with [[' + defLabel.trim() + ']].');
      loadDefs();
    } catch (e: any) { toast.error(e?.message || 'Save failed'); }
    finally { setSavingDef(false); }
  };
  const deleteDef = async (d: TermDef) => {
    if (!wsBase) return;
    try {
      await apiFetch(`${wsBase}/terms/${encodeURIComponent(d.term_id)}`, { method: 'DELETE' });
      toast.success('Definition removed.');
      loadDefs();
    } catch (e: any) { toast.error(e?.message || 'Delete failed'); }
  };
  const [backlinksFor, setBacklinksFor] = useState<string | null>(null);
  const [backlinks, setBacklinks] = useState<{ id: string; title: string }[]>([]);
  const toggleBacklinks = async (d: TermDef) => {
    if (!wsBase) return;
    if (backlinksFor === d.term_id) { setBacklinksFor(null); return; }
    try {
      const r = await apiFetch<{ backlinks: { id: string; title: string }[] }>(
        `${wsBase}/terms/backlinks?label=${encodeURIComponent(d.label)}`);
      setBacklinks(r.backlinks || []); setBacklinksFor(d.term_id);
    } catch (e: any) { toast.error(e?.message || 'Backlinks failed'); }
  };

  // All glossary terms (extracted ∪ authored) + durable removal + the removed-terms list (atlas #664).
  const [allTerms, setAllTerms] = useState<AllTerm[] | null>(null);
  const [termQuery, setTermQuery] = useState('');
  const loadAllTerms = useCallback(async () => {
    if (!wsBase) { setAllTerms(null); return; }
    try { const r = await apiFetch<{ terms: AllTerm[] }>(`${wsBase}/terms/all`); setAllTerms(r.terms || []); }
    catch { setAllTerms([]); }
  }, [wsBase]);
  useEffect(() => { loadAllTerms(); }, [loadAllTerms]);

  // Which docs a term appears in — lazily fetched per term_id, click to expand (atlas #693).
  const [termDocs, setTermDocs] = useState<Record<string, { document_id: string; title: string }[]>>({});
  const [termDocsBusy, setTermDocsBusy] = useState<string | null>(null);
  const toggleTermDocs = async (t: AllTerm) => {
    if (!wsBase) return;
    if (termDocs[t.term_id]) { setTermDocs((m) => { const n = { ...m }; delete n[t.term_id]; return n; }); return; }
    setTermDocsBusy(t.term_id);
    try {
      const r = await apiFetch<{ docs: { document_id: string; title: string }[] }>(
        `${wsBase}/terms/mention-docs?term_id=${encodeURIComponent(t.term_id)}`);
      setTermDocs((m) => ({ ...m, [t.term_id]: r.docs || [] }));
    } catch (e: any) { toast.error(e?.message || 'Could not load documents'); }
    finally { setTermDocsBusy(null); }
  };

  const [blocked, setBlocked] = useState<Blocked[] | null>(null);
  const loadBlocked = useCallback(async () => {
    if (!wsBase) { setBlocked(null); return; }
    try { const r = await apiFetch<{ blocked: Blocked[] }>(`${wsBase}/blocklist`); setBlocked(r.blocked || []); }
    catch { setBlocked([]); }
  }, [wsBase]);
  useEffect(() => { loadBlocked(); }, [loadBlocked]);

  const [removing, setRemoving] = useState<string | null>(null);
  const removeTerm = async (t: AllTerm, mode: 'soft' | 'hard') => {
    if (!wsBase) return;
    if (mode === 'hard' && !window.confirm(
      `Delete "${t.label}" permanently? Its definition is deleted and it won't be re-extracted from documents. You can un-block it later, but the definition won't come back.`)) return;
    setRemoving(t.term_id);
    try {
      await apiFetch(`${wsBase}/terms/remove`, {
        method: 'POST', body: JSON.stringify({ term_id: t.term_id, label: t.label, mode }),
      });
      toast.success(mode === 'soft'
        ? `Hid "${t.label}" — its definition is kept; Restore to bring it back.`
        : `Deleted "${t.label}" from the glossary.`);
      loadAllTerms(); loadBlocked(); loadDefs();
    } catch (e: any) { toast.error(e?.message || 'Remove failed'); }
    finally { setRemoving(null); }
  };
  const unblock = async (b: Blocked) => {
    if (!wsBase) return;
    try {
      await apiFetch(`${wsBase}/blocklist/${encodeURIComponent(b.term_id)}`, { method: 'DELETE' });
      toast.success(b.mode === 'soft'
        ? `Restored "${b.label}" — its definition is back in the glossary.`
        : `Un-blocked "${b.label}" — it can be re-extracted from documents again.`);
      loadBlocked(); loadAllTerms(); loadDefs();
    } catch (e: any) { toast.error(e?.message || 'Un-block failed'); }
  };
  const filteredTerms = (allTerms ?? []).filter(
    (t) => !termQuery.trim() || t.label.toLowerCase().includes(termQuery.trim().toLowerCase()));

  if (!wsBase) return null;
  const cleanupCount = (dupes?.length ?? 0) + (conflicts?.length ?? 0);
  const activityCount = (aliases?.length ?? 0) + (resolutions?.length ?? 0) + (blocked?.length ?? 0);
  const countChip = (n: number) => n > 0
    ? <span className="ml-1 rounded-full bg-muted px-1.5 text-[10px] tabular-nums text-muted-foreground">{n}</span> : null;

  return (
    <div className="space-y-3">
      {wsSlug && (
        <p className="text-[11px] text-muted-foreground">
          Detection is AI-assisted; a human approves every change in{' '}
          <a href={`/workspaces/${wsSlug}/governance`} className="text-primary hover:underline">Governance → Proposals</a>.
        </p>
      )}
      <Tabs value={sub} onValueChange={(v) => setSub(v as SubTab)}>
        <TabsList>
          <TabsTrigger value="terms" className="gap-1.5"><BookOpen className="h-4 w-4" /> Terms{countChip(allTerms?.length ?? 0)}</TabsTrigger>
          <TabsTrigger value="cleanup" className="gap-1.5"><Sparkles className="h-4 w-4" /> Cleanup{countChip(cleanupCount)}</TabsTrigger>
          <TabsTrigger value="activity" className="gap-1.5"><CheckCircle2 className="h-4 w-4" /> Activity{countChip(activityCount)}</TabsTrigger>
        </TabsList>

        {/* ── TERMS: author definitions + browse/remove the whole glossary ── */}
        <TabsContent value="terms" className="mt-4 space-y-5">
          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="flex items-center gap-1.5 text-sm font-medium"><BookOpen className="h-4 w-4" /> Definitions</h4>
              <Button size="sm" variant="outline" className="gap-1" onClick={() => setShowDefForm((v) => !v)}>
                <Plus className="h-3.5 w-3.5" /> Add definition
              </Button>
            </div>
            <p className="text-[11px] text-muted-foreground">
              Write a term&apos;s canonical meaning once; reference it in any PRD with{' '}
              <code className="rounded bg-muted px-1">[[term]]</code> — it renders with the definition on hover.
            </p>
            {showDefForm && (
              <div className="space-y-1.5 rounded-md border p-2">
                <Input value={defLabel} onChange={(e) => setDefLabel(e.target.value)}
                  placeholder="Term (e.g. OMS)" className="h-8 text-sm" />
                <Textarea value={defBody} onChange={(e) => setDefBody(e.target.value)} rows={2}
                  className="text-xs" placeholder="Definition…" />
                <div className="flex justify-end gap-2">
                  <Button size="sm" variant="ghost" onClick={() => { setShowDefForm(false); setDefLabel(''); setDefBody(''); }}>Cancel</Button>
                  <Button size="sm" disabled={savingDef || !defLabel.trim() || !defBody.trim()} onClick={saveDef}>
                    {savingDef && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save definition
                  </Button>
                </div>
              </div>
            )}
            {defs === null ? (
              <p className="text-xs text-muted-foreground">Loading…</p>
            ) : defs.length === 0 ? (
              <p className="text-xs text-muted-foreground">No definitions yet — add one above.</p>
            ) : (
              <ul className="space-y-1.5">
                {defs.map((d) => (
                  <li key={d.term_id} className="space-y-1 rounded-md border px-2.5 py-1.5 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{d.label}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${STATUS_CLS[d.status] || STATUS_CLS.suggested}`}>{d.status}</span>
                      <div className="ml-auto flex items-center gap-1">
                        <Button size="sm" variant="ghost" title="Edit" onClick={() => { setShowDefForm(true); setDefLabel(d.label); setDefBody(d.definition); }}><Pencil className="h-4 w-4" /></Button>
                        <Button size="sm" variant="ghost" title="Backlinks" onClick={() => toggleBacklinks(d)}><Link2 className="h-4 w-4" /></Button>
                        <Button size="sm" variant="ghost" className="text-red-600 hover:text-red-700" title="Delete" onClick={() => deleteDef(d)}><Trash2 className="h-4 w-4" /></Button>
                      </div>
                    </div>
                    <p className="text-xs text-muted-foreground">{d.definition}</p>
                    {backlinksFor === d.term_id && (
                      <div className="rounded-md bg-muted/40 p-2 text-[11px] text-muted-foreground">
                        {backlinks.length === 0 ? 'Not referenced by any doc yet.' : (
                          <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                            <span>Referenced in:</span>
                            {backlinks.map((b, i) => (
                              <span key={b.id}>
                                {wsSlug ? (
                                  <a href={`/workspaces/${wsSlug}/docs/${b.id}`} className="text-muted-foreground hover:text-foreground hover:underline">{b.title || 'Untitled'}</a>
                                ) : (b.title || 'Untitled')}
                                {i < backlinks.length - 1 ? ',' : ''}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="space-y-2">
            <div className="flex items-center justify-between">
              <h4 className="flex items-center gap-1.5 text-sm font-medium"><ListTree className="h-4 w-4" /> All terms</h4>
              <span className="text-[11px] text-muted-foreground">{allTerms?.length ?? 0} term{(allTerms?.length ?? 0) === 1 ? '' : 's'}</span>
            </div>
            <p className="text-[11px] text-muted-foreground">
              Every term in the glossary — pulled from documents, seeded, or authored. <strong>Hide</strong> keeps its
              definition but removes it (Restore later); <strong>Delete</strong> purges it. Both keep it out even after
              re-ingesting the source docs.
            </p>
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input value={termQuery} onChange={(e) => setTermQuery(e.target.value)}
                placeholder="Filter terms…" className="h-8 pl-7 text-sm" />
            </div>
            {allTerms === null ? (
              <p className="text-xs text-muted-foreground">Loading…</p>
            ) : filteredTerms.length === 0 ? (
              <p className="text-xs text-muted-foreground">{termQuery ? 'No terms match.' : 'No terms in the glossary yet.'}</p>
            ) : (
              <ul className="max-h-96 space-y-1.5 overflow-y-auto pr-1">
                {filteredTerms.map((t) => (
                  <li key={t.term_id} className="flex flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                    <span className="font-medium">{t.label}</span>
                    <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${STATUS_CLS[t.status] || STATUS_CLS.extracted}`}>{t.status}</span>
                    {t.doc_count > 0 ? (
                      <button type="button" onClick={() => toggleTermDocs(t)}
                        className="inline-flex items-center gap-1 text-[11px] text-muted-foreground underline decoration-dotted underline-offset-2 hover:text-foreground">
                        {termDocsBusy === t.term_id && <Loader2 className="h-3 w-3 animate-spin" />}
                        {t.doc_count} doc{t.doc_count === 1 ? '' : 's'}
                      </button>
                    ) : (
                      <span className="text-[11px] text-muted-foreground">not in any doc</span>
                    )}
                    <div className="ml-auto flex items-center gap-1">
                      {removing === t.term_id && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
                      <Button size="sm" variant="ghost" disabled={removing === t.term_id}
                        title="Hide from the glossary but keep the definition (restore later)"
                        onClick={() => removeTerm(t, 'soft')}>
                        <EyeOff className="mr-1 h-4 w-4" /> Hide
                      </Button>
                      <Button size="sm" variant="ghost" className="text-red-600 hover:text-red-700"
                        disabled={removing === t.term_id}
                        title="Delete permanently (removes the definition too)"
                        onClick={() => removeTerm(t, 'hard')}>
                        <Trash2 className="mr-1 h-4 w-4" /> Delete
                      </Button>
                    </div>
                    {/* The documents this term appears in — on click (atlas #693). */}
                    {termDocs[t.term_id] && (
                      <div className="w-full border-t pt-1.5">
                        {termDocs[t.term_id].length === 0 ? (
                          <p className="text-[11px] text-muted-foreground">No linkable documents.</p>
                        ) : (
                          <ul className="space-y-0.5">
                            {termDocs[t.term_id].map((d) => (
                              <li key={d.document_id} className="text-[11px]">
                                <a href={`/workspaces/${wsSlug}/docs/${d.document_id}`}
                                  className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground hover:underline">
                                  <BookOpen className="h-3 w-3" /> {d.title || 'Untitled'}
                                </a>
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </TabsContent>

        {/* ── CLEANUP: AI-found duplicates + conflicting definitions ── */}
        <TabsContent value="cleanup" className="mt-4 space-y-5">
            {/* Duplicate terms */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h4 className="flex items-center gap-1.5 text-sm font-medium"><GitMerge className="h-4 w-4" /> Duplicate terms</h4>
                <Button size="sm" variant="outline" onClick={scanDupes} disabled={dupeBusy || !base}>
                  {dupeBusy && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} {lastDedupAt?.ran_at ? 'Re-scan' : 'Scan'}
                </Button>
              </div>
              {lastDedupAt?.ran_at && (
                <p className="text-[11px] text-muted-foreground">
                  Last scanned {agoLabel(lastDedupAt.ran_at)}{lastDedupAt.ran_by_username ? ` by ${lastDedupAt.ran_by_username}` : ''}.
                </p>
              )}
              {dupes === null ? (
                <p className="text-xs text-muted-foreground">Scan to find near-duplicate terms (AI-assisted; may take a few seconds).</p>
              ) : dupes.length === 0 ? (
                <p className="text-xs text-muted-foreground">No duplicate terms found.</p>
              ) : (
                <ul className="space-y-1.5">
                  {dupes.map((p) => {
                    const key = `${p.a.id}|${p.b.id}`; const done = proposed.has(key);
                    return (
                      <li key={key} className="flex flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                        <span className="font-medium">{p.a.label}</span>
                        <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                        <span className="font-medium">{p.canonical}</span>
                        <BandChip band={p.band} confidence={p.confidence} />
                        {p.shared_docs > 0 ? (
                          <button type="button" onClick={() => toggleSharedDocs(p)}
                            className="inline-flex items-center gap-1 text-[11px] text-muted-foreground underline decoration-dotted underline-offset-2 hover:text-foreground">
                            {sharedBusy === key && <Loader2 className="h-3 w-3 animate-spin" />}
                            {p.shared_docs} shared doc{p.shared_docs === 1 ? '' : 's'}
                          </button>
                        ) : (
                          <span className="text-[11px] text-muted-foreground">0 shared docs</span>
                        )}
                        <Button size="sm" variant={done ? 'ghost' : 'outline'} className="ml-auto"
                          disabled={done || proposing === key} onClick={() => proposeMerge(p)}>
                          {proposing === key && <Loader2 className="mr-1 h-4 w-4 animate-spin" />}
                          {done ? 'Proposed' : 'Propose merge'}
                        </Button>
                        {/* The docs that mention both terms — the evidence, on click (atlas #684). */}
                        {sharedDocs[key] && (
                          <div className="w-full border-t pt-1.5">
                            {sharedDocs[key].length === 0 ? (
                              <p className="text-[11px] text-muted-foreground">No linkable documents.</p>
                            ) : (
                              <ul className="space-y-0.5">
                                {sharedDocs[key].map((d) => (
                                  <li key={d.document_id} className="text-[11px]">
                                    <a href={`/workspaces/${wsSlug}/docs/${d.document_id}`}
                                      className="inline-flex items-center gap-1 text-muted-foreground hover:text-foreground hover:underline">
                                      <BookOpen className="h-3 w-3" /> {d.title || 'Untitled'}
                                    </a>
                                  </li>
                                ))}
                              </ul>
                            )}
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>

            {/* Conflicting definitions */}
            <section className="space-y-2">
              <div className="flex items-center justify-between">
                <h4 className="flex items-center gap-1.5 text-sm font-medium"><AlertTriangle className="h-4 w-4" /> Conflicting definitions</h4>
                <Button size="sm" variant="outline" onClick={scanConflicts} disabled={confBusy || !base}>
                  {confBusy && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} {lastConflictAt?.ran_at ? 'Re-scan' : 'Scan'}
                </Button>
              </div>
              {lastConflictAt?.ran_at && (
                <p className="text-[11px] text-muted-foreground">
                  Last scanned {agoLabel(lastConflictAt.ran_at)}{lastConflictAt.ran_by_username ? ` by ${lastConflictAt.ran_by_username}` : ''}.
                </p>
              )}
              {conflicts === null ? (
                <p className="text-xs text-muted-foreground">Scan to find terms defined differently across docs (AI-assisted).</p>
              ) : conflicts.length === 0 ? (
                <p className="text-xs text-muted-foreground">No conflicting definitions found.</p>
              ) : (
                <ul className="space-y-1.5">
                  {conflicts.map((c) => {
                    const open = resolvingTerm === c.term_id; const done = resolvedProposed.has(c.term_id);
                    return (
                      <li key={c.term_id} className="space-y-1 rounded-md border px-2.5 py-1.5 text-sm">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{c.label}</span>
                          <BandChip band={c.band} confidence={c.confidence} />
                          <span className="text-[11px] text-muted-foreground">{c.definitions.length} docs</span>
                          <Button size="sm" variant={done ? 'ghost' : 'outline'} className="ml-auto" disabled={done}
                            onClick={() => { setResolvingTerm(open ? null : c.term_id); setDefText(''); }}>
                            {done ? 'Proposed' : open ? 'Cancel' : 'Resolve'}
                          </Button>
                        </div>
                        {c.summary && <p className="text-xs text-muted-foreground">{c.summary}</p>}
                        {open && (
                          <div className="space-y-2 rounded-md bg-muted/40 p-2">
                            <p className="text-[10px] uppercase tracking-wide text-muted-foreground">How each doc defines it</p>
                            {c.definitions.map((d, i) => (
                              <div key={i} className="text-[11px]">
                                {d.document_id && wsSlug && (
                                  <a href={`/workspaces/${wsSlug}/docs/${d.document_id}`}
                                    className="inline-flex items-center gap-1 font-medium text-muted-foreground hover:text-foreground hover:underline">
                                    <BookOpen className="h-3 w-3" /> {d.doc_title || 'Untitled'}
                                  </a>
                                )}
                                <p className="text-muted-foreground">{d.document_id ? '' : '• '}{d.snippet}</p>
                              </div>
                            ))}
                            <Textarea value={defText} onChange={(e) => setDefText(e.target.value)} rows={2}
                              className="text-xs" placeholder="Declare the authoritative definition for this term…" />
                            <div className="flex justify-end">
                              <Button size="sm" disabled={savingResolve || !defText.trim()} onClick={() => submitResolve(c)}>
                                {savingResolve && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Propose resolution
                              </Button>
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
        </TabsContent>

        {/* ── ACTIVITY: what's been done — applied merges / resolved / removed (records + undo) ── */}
        <TabsContent value="activity" className="mt-4 space-y-5">
            {/* Applied merges */}
            <section className="space-y-2">
              <h4 className="flex items-center gap-1.5 text-sm font-medium"><Combine className="h-4 w-4" /> Applied merges</h4>
              {aliases === null ? (
                <p className="text-xs text-muted-foreground">Loading…</p>
              ) : aliases.length === 0 ? (
                <p className="text-xs text-muted-foreground">No merges applied yet.</p>
              ) : (
                <ul className="space-y-1.5">
                  {aliases.map((a) => (
                    <li key={a.alias_term_id} className="flex flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                      <span className="text-muted-foreground line-through">{a.alias_label}</span>
                      <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="font-medium">{a.canonical_label}</span>
                      <Button size="sm" variant="ghost" className="ml-auto text-red-600 hover:text-red-700" onClick={() => unmerge(a)}>
                        <Trash2 className="mr-1 h-4 w-4" /> Un-merge
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Resolved conflicts */}
            <section className="space-y-2">
              <h4 className="flex items-center gap-1.5 text-sm font-medium"><CheckCircle2 className="h-4 w-4" /> Resolved terms</h4>
              {resolutions === null ? (
                <p className="text-xs text-muted-foreground">Loading…</p>
              ) : resolutions.length === 0 ? (
                <p className="text-xs text-muted-foreground">No resolved conflicts yet.</p>
              ) : (
                <ul className="space-y-1.5">
                  {resolutions.map((r) => (
                    <li key={r.term_id} className="flex flex-wrap items-start gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                      <div className="min-w-0 flex-1">
                        <span className="font-medium">{r.label}</span>
                        <p className="text-xs text-muted-foreground">{r.canonical_definition}</p>
                      </div>
                      <Button size="sm" variant="ghost" className="text-red-600 hover:text-red-700" onClick={() => unresolve(r.term_id)}>
                        <Trash2 className="mr-1 h-4 w-4" /> Un-resolve
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {/* Removed terms (blocklist) — hidden (soft, definition kept) or deleted (hard); restore/un-block (atlas #664/#665). */}
            <section className="space-y-2">
              <h4 className="flex items-center gap-1.5 text-sm font-medium"><Ban className="h-4 w-4" /> Removed terms</h4>
              {blocked === null ? (
                <p className="text-xs text-muted-foreground">Loading…</p>
              ) : blocked.length === 0 ? (
                <p className="text-xs text-muted-foreground">No terms removed. Hidden or deleted terms stay out of the glossary even after re-ingesting docs.</p>
              ) : (
                <ul className="space-y-1.5">
                  {blocked.map((b) => {
                    const soft = (b.mode || 'hard') === 'soft';
                    return (
                      <li key={b.term_id} className="flex flex-wrap items-center gap-2 rounded-md border px-2.5 py-1.5 text-sm">
                        <span className="text-muted-foreground line-through">{b.label}</span>
                        <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] font-medium uppercase text-muted-foreground">
                          {soft ? 'hidden' : 'deleted'}
                        </span>
                        {b.reason && <span className="text-[11px] text-muted-foreground">— {b.reason}</span>}
                        <Button size="sm" variant="ghost" className="ml-auto"
                          title={soft ? 'Restore (brings the definition back)' : 'Un-block (allows re-extraction; definition is gone)'}
                          onClick={() => unblock(b)}>
                          <RotateCcw className="mr-1 h-4 w-4" /> {soft ? 'Restore' : 'Un-block'}
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
        </TabsContent>
      </Tabs>
    </div>
  );
}
