'use client';

// "Spec" tab — renders the active spec's current content (markdown) read-only in the right pane,
// so you can read the drafted spec without leaving the Builder. Live drafting streams in the chat;
// this shows the saved document.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { FileText, Loader2, ExternalLink, ShieldCheck, AlertTriangle, Wand2, X, Boxes, History, RotateCcw, ArrowLeft, MessageSquare } from 'lucide-react';
import { DocumentPropertiesPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-properties-panel';
import { DocumentGovernancePanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/document-governance-panel';
import { LineCommentsView } from '@/app/(app)/[owner]/[repo]/docs/[docId]/line-comments-view';
import { DocAnnotationLayer } from '@/app/(app)/[owner]/[repo]/docs/[docId]/doc-annotation-layer';
import { renderMarkdown } from '@/lib/render-markdown';

interface Doc {
  id: string;
  title: string;
  readiness?: string;
  content_text?: string;
  current_revision?: { content_text?: string; revision_number?: number } | null;
  // What project context the writer grounded the last generation on (atlas #401).
  grounding?: { specs?: number; code?: number; issues?: number } | null;
}

// A revision summary from GET …/revisions (newest first; content fetched on demand).
interface Rev {
  id: string;
  revision_number: number;
  summary?: string | null;
  created_at?: string | null;
}

// Structure conformance vs the document type's template (atlas #372) — the readiness badge.
interface Lint {
  checked: boolean;
  conforms: boolean;
  missing: string[];
  // Unified conformance (atlas #408): combined human-readable issues = missing sections + content-rule
  // violations. Falls back to `missing` for older responses.
  issues?: string[];
  rule_violations?: { path: string; title: string; rule: string; message: string }[];
  template_slug?: string | null;
}

const MD_CLASS =
  'text-sm leading-relaxed break-words ' +
  '[&_h1]:mt-4 [&_h1]:text-lg [&_h1]:font-bold ' +
  '[&_h2]:mt-3 [&_h2]:text-base [&_h2]:font-semibold ' +
  '[&_h3]:mt-2 [&_h3]:font-medium ' +
  '[&_p]:my-2 [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-0.5 ' +
  '[&_a]:text-primary [&_a]:underline [&_strong]:font-semibold [&_hr]:my-3 ' +
  '[&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:text-[13px] ' +
  '[&_pre]:my-2 [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-muted [&_pre]:p-3 ' +
  '[&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground ' +
  '[&_table]:my-2 [&_table]:w-full [&_th]:border [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_td]:border [&_td]:px-2 [&_td]:py-1';

export function BuilderSpec({ owner, repo, docId, refreshTick, annotate: annotateProp, onAnnotateChange }: { owner: string; repo: string; docId?: string; refreshTick?: number; annotate?: boolean; onAnnotateChange?: (v: boolean) => void }) {
  const [doc, setDoc] = useState<Doc | null>(null);
  const [loading, setLoading] = useState(false);
  const [lint, setLint] = useState<Lint | null>(null);
  // Section-scoped refine (atlas #401) — rewrite ONE section, splice back, rest untouched.
  const [refineOpen, setRefineOpen] = useState(false);
  const [refineSection, setRefineSection] = useState('');
  const [refineInstruction, setRefineInstruction] = useState('');
  const [refining, setRefining] = useState(false);
  const [refineError, setRefineError] = useState<string | null>(null);
  // Revision history (atlas) — list, preview a past revision, revert. Read from the same endpoints
  // the full doc editor uses; surfaced here so history is reachable without leaving the Builder.
  const [historyOpen, setHistoryOpen] = useState(false);
  const [revisions, setRevisions] = useState<Rev[] | null>(null);
  const [viewingRev, setViewingRev] = useState<{ n: number; content: string } | null>(null);
  const [reverting, setReverting] = useState(false);
  // Annotate mode (atlas #254): swap the rendered spec for the line-comment view (the "+" gutter),
  // so you can leave line-anchored comments/annotations on the spec without leaving the Builder.
  // Controllable: when the parent (SpecActions toolbar) drives it, use that; else keep local state.
  const [internalAnnotate, setInternalAnnotate] = useState(false);
  const annotate = annotateProp ?? internalAnnotate;
  const setAnnotate = onAnnotateChange ?? setInternalAnnotate;

  useEffect(() => {
    if (!docId) { setDoc(null); return; }
    setLoading(true);
    let cancelled = false;
    apiFetch<Doc>(`/repos/${owner}/${repo}/documents/${docId}`)
      .then((d) => { if (!cancelled) setDoc(d); })
      .catch(() => { if (!cancelled) setDoc(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo, docId, refreshTick]);

  // Structure conformance — computed on read, so it reflects live edits (not just the draft).
  useEffect(() => {
    if (!docId) { setLint(null); return; }
    let cancelled = false;
    apiFetch<Lint>(`/repos/${owner}/${repo}/documents/${docId}/structure-lint`)
      .then((l) => { if (!cancelled) setLint(l); })
      .catch(() => { if (!cancelled) setLint(null); });
    return () => { cancelled = true; };
  }, [owner, repo, docId, refreshTick]);

  // Switching spec resets the history view.
  useEffect(() => { setHistoryOpen(false); setViewingRev(null); setRevisions(null); }, [docId]);

  // If the doc already has line-anchored comments, open the annotate view automatically so existing
  // annotations are visible without toggling. Reset per doc; the user can still toggle back to read.
  useEffect(() => {
    setAnnotate(false);
    if (!docId) return;
    let cancelled = false;
    apiFetch<Array<{ line_start?: number | null }>>(`/repos/${owner}/${repo}/documents/${docId}/comments`)
      .then((cs) => {
        if (!cancelled && Array.isArray(cs) && cs.some((c) => c.line_start != null)) setAnnotate(true);
      })
      .catch(() => { /* best-effort — annotate stays a manual toggle if this fails */ });
    return () => { cancelled = true; };
  }, [owner, repo, docId]);

  // Load the revision list when history opens (and after a revert).
  useEffect(() => {
    if (!historyOpen || !docId) return;
    let cancelled = false;
    apiFetch<Rev[]>(`/repos/${owner}/${repo}/documents/${docId}/revisions`)
      .then((r) => { if (!cancelled) setRevisions(Array.isArray(r) ? r : []); })
      .catch(() => { if (!cancelled) setRevisions([]); });
    return () => { cancelled = true; };
  }, [historyOpen, owner, repo, docId, refreshTick]);

  const viewRevision = async (r: Rev) => {
    try {
      const full = await apiFetch<{ content_text?: string }>(
        `/repos/${owner}/${repo}/documents/${docId}/revisions/${r.id}`);
      setViewingRev({ n: r.revision_number, content: (full?.content_text || '').trim() });
    } catch { toast.error('Could not load that revision.'); }
  };

  const revertTo = async (n: number) => {
    if (!docId || reverting) return;
    setReverting(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/revert`, {
        method: 'POST', body: JSON.stringify({ revision_number: n }),
      });
      toast.success(`Reverted to v${n}`);
      setViewingRev(null);
      setHistoryOpen(false);
      const d = await apiFetch<Doc>(`/repos/${owner}/${repo}/documents/${docId}`);
      setDoc(d);
    } catch (e: any) {
      toast.error(e?.message === undefined ? 'Revert failed' : (e.message || 'Revert failed'));
    } finally {
      setReverting(false);
    }
  };

  function relTime(iso?: string | null): string {
    if (!iso) return '';
    const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return 'just now';
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    return `${Math.floor(s / 86400)}d ago`;
  }

  if (!docId) return <div className="text-sm text-muted-foreground">Generate or pick a spec to read it here.</div>;
  if (loading && !doc) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (!doc) return <div className="text-sm text-muted-foreground">Couldn&apos;t load the spec.</div>;

  const body = (doc.content_text || doc.current_revision?.content_text || '').trim();

  // Section headings (## and deeper) the user can target for a scoped refine.
  const sections: string[] = [];
  for (const line of body.split('\n')) {
    const m = line.match(/^(#{2,6})\s+(.+?)\s*#*\s*$/);
    if (m) sections.push(m[2].trim());
  }

  async function runRefine() {
    const section = refineSection || sections[0];
    if (!docId || !section || !refineInstruction.trim() || refining) return;
    setRefining(true); setRefineError(null);
    try {
      const res = await apiFetch<{ content_text: string }>(
        `/repos/${owner}/${repo}/documents/${docId}/sections/refine`,
        { method: 'POST', body: JSON.stringify({ section_title: section, instruction: refineInstruction.trim() }) },
      );
      setDoc((d) => (d ? { ...d, content_text: res.content_text } : d));
      setRefineInstruction(''); setRefineOpen(false);
      // The refine may have changed which required sections are present — refresh the badge.
      apiFetch<Lint>(`/repos/${owner}/${repo}/documents/${docId}/structure-lint`)
        .then((l) => setLint(l)).catch(() => {});
    } catch (e: any) {
      setRefineError(e?.message || 'Refine failed');
    } finally {
      setRefining(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 border-b pb-2">
        <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate font-medium">{doc.title || 'Untitled'}</span>
        {lint?.checked && (
          lint.conforms ? (
            <span
              className="inline-flex shrink-0 items-center gap-1 rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
              title="Conforms to this document type's structure template"
            >
              <ShieldCheck className="h-3 w-3" /> Structure
            </span>
          ) : (
            <span
              className="inline-flex shrink-0 items-center gap-1 rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
              title={(lint.issues?.length ? lint.issues : lint.missing).join(', ')}
            >
              <AlertTriangle className="h-3 w-3" /> {(lint.issues?.length ?? lint.missing.length)}{' '}
              {(lint.issues?.length ?? lint.missing.length) === 1 ? 'issue' : 'issues'}
            </span>
          )
        )}
        {doc.readiness && (
          <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase text-muted-foreground">{doc.readiness}</span>
        )}
        {body && sections.length > 0 && (
          <button
            type="button"
            onClick={() => setRefineOpen((o) => !o)}
            className="inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-[hsl(var(--copper))] hover:bg-[hsl(var(--copper-soft))]"
          >
            <Wand2 className="h-3.5 w-3.5" /> Refine
          </button>
        )}
        {body && !onAnnotateChange && (
          <button
            type="button"
            onClick={() => setAnnotate(!annotate)}
            className={
              'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-xs ' +
              (annotate ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-accent hover:text-foreground')
            }
            title="Comment on specific lines"
          >
            <MessageSquare className="h-3.5 w-3.5" /> {annotate ? 'Exit annotate' : 'Annotate'}
          </button>
        )}
        <button
          type="button"
          onClick={() => { setHistoryOpen((o) => !o); setViewingRev(null); }}
          title="Revision history"
          className={`inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-xs hover:bg-muted ${historyOpen ? 'bg-muted text-foreground' : 'text-muted-foreground'}`}
        >
          <History className="h-3.5 w-3.5" /> History
        </button>
        <Link href={`/${owner}/${repo}/docs/${doc.id}`} className="shrink-0 text-xs text-primary hover:underline">
          <ExternalLink className="mr-0.5 inline h-3 w-3" />Open
        </Link>
      </div>

      {doc.grounding && (doc.grounding.specs || doc.grounding.code || doc.grounding.issues) ? (
        <div className="flex items-center gap-1.5 text-[11px] text-muted-foreground" title="Project context the writer grounded this draft on">
          <Boxes className="h-3 w-3 shrink-0" />
          <span>
            Grounded on{' '}
            {[
              doc.grounding.specs ? `${doc.grounding.specs} spec${doc.grounding.specs === 1 ? '' : 's'}` : null,
              doc.grounding.code ? `${doc.grounding.code} code` : null,
              doc.grounding.issues ? `${doc.grounding.issues} issue${doc.grounding.issues === 1 ? '' : 's'}` : null,
            ].filter(Boolean).join(' · ')}
          </span>
        </div>
      ) : null}

      {refineOpen && sections.length > 0 && (
        <div className="space-y-2 rounded-md border border-[hsl(var(--copper-border))] bg-[hsl(var(--copper-soft))]/30 p-3">
          <div className="flex items-center gap-2">
            <Wand2 className="h-4 w-4 text-[hsl(var(--copper))]" />
            <span className="text-sm font-medium">Refine a section</span>
            <button
              type="button"
              onClick={() => setRefineOpen(false)}
              className="ml-auto text-muted-foreground hover:text-foreground"
              aria-label="Close"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
          <select
            value={refineSection || sections[0] || ''}
            onChange={(e) => setRefineSection(e.target.value)}
            disabled={refining}
            className="h-8 w-full rounded-md border bg-background px-2 text-sm"
          >
            {sections.map((s, i) => (
              <option key={`${s}-${i}`} value={s}>{s}</option>
            ))}
          </select>
          <textarea
            value={refineInstruction}
            onChange={(e) => setRefineInstruction(e.target.value)}
            rows={3}
            disabled={refining}
            placeholder="What should change in this section? (e.g. add a rate-limit requirement)"
            className="w-full rounded-md border bg-background p-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring"
          />
          {refineError && <p className="text-xs text-destructive">{refineError}</p>}
          <div className="flex items-center gap-2">
            <Button size="sm" onClick={runRefine} disabled={refining || !refineInstruction.trim()}>
              {refining ? <Loader2 className="mr-1 h-4 w-4 animate-spin" /> : <Wand2 className="mr-1 h-4 w-4" />}
              Refine section
            </Button>
            <span className="text-[11px] text-muted-foreground">Rewrites only this section — the rest stays untouched.</span>
          </div>
        </div>
      )}

      {lint?.checked && !lint.conforms && (
        <div className="flex items-start gap-1.5 rounded-md border border-amber-300 bg-amber-50 px-2 py-1.5 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Structure issues for this document type:{' '}
            <span className="font-medium">{(lint.issues?.length ? lint.issues : lint.missing).join('; ')}</span>
          </span>
        </div>
      )}
      {historyOpen ? (
        <div className="space-y-2">
          {viewingRev ? (
            <>
              <div className="flex items-center gap-2 border-b pb-2">
                <button type="button" onClick={() => setViewingRev(null)}
                  className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
                  <ArrowLeft className="h-3.5 w-3.5" /> Back
                </button>
                <span className="text-sm font-medium">Revision v{viewingRev.n}</span>
                <Button size="sm" variant="outline" className="ml-auto h-7 gap-1 text-xs"
                  disabled={reverting} onClick={() => revertTo(viewingRev.n)}>
                  {reverting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />}
                  Revert to this
                </Button>
              </div>
              {viewingRev.content ? (
                <div className={MD_CLASS}>
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{viewingRev.content}</ReactMarkdown>
                </div>
              ) : (
                <div className="text-sm text-muted-foreground">This revision has no content.</div>
              )}
            </>
          ) : revisions === null ? (
            <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : revisions.length === 0 ? (
            <div className="text-sm text-muted-foreground">No revision history yet.</div>
          ) : (
            <ul className="divide-y divide-border/60 rounded-md border">
              {revisions.map((r, i) => (
                <li key={r.id}>
                  <button type="button" onClick={() => viewRevision(r)}
                    className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/50">
                    <span className="font-mono text-xs text-muted-foreground">v{r.revision_number}</span>
                    <span className="min-w-0 flex-1 truncate">{r.summary || 'Revision'}</span>
                    {i === 0 && <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">current</span>}
                    <span className="shrink-0 text-[11px] text-muted-foreground">{relTime(r.created_at)}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : body ? (
        annotate ? (
          <LineCommentsView
            owner={owner}
            repo={repo}
            docId={doc.id}
            content={body}
            revisionNumber={doc.current_revision?.revision_number ?? 0}
          />
        ) : (
          // Read view = the span-annotation layer (#540): existing highlight-to-issue annotations
          // show inline, and selecting text offers "Create issue from selection". Fail-open — if the
          // annotations endpoint is off it just renders the spec. Toggle "Annotate" for line comments.
          <DocAnnotationLayer owner={owner} repo={repo} docId={doc.id} html={renderMarkdown(body)} />
        )
      ) : (
        <div className="text-sm text-muted-foreground">
          This spec is still empty — it fills in as the writer drafts it (live drafting streams in the chat).
        </div>
      )}

      {/* Custom metadata (DMS governance) — reachable in the Builder, not just the doc page. */}
      {docId && !historyOpen && <DocumentPropertiesPanel owner={owner} repo={repo} docId={docId} />}
      {docId && !historyOpen && <DocumentGovernancePanel owner={owner} repo={repo} docId={docId} />}
    </div>
  );
}
