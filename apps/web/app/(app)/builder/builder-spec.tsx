'use client';

// "Spec" tab — renders the active spec's current content (markdown) read-only in the right pane,
// so you can read the drafted spec without leaving the Builder. Live drafting streams in the chat;
// this shows the saved document. Refine and revision History live in the SpecActions toolbar / chat
// commands, so they're not duplicated in this header.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { FileText, Loader2, ExternalLink, ShieldCheck, AlertTriangle, Boxes, MessageSquare, GitBranch, Check, X } from 'lucide-react';
import { LineCommentsView } from '@/app/(app)/[owner]/[repo]/docs/[docId]/line-comments-view';
import { DocAnnotationLayer } from '@/app/(app)/[owner]/[repo]/docs/[docId]/doc-annotation-layer';
import { renderMarkdown } from '@/lib/render-markdown';

interface RevInfo { id: string; revision_number: number; is_live?: boolean; is_draft?: boolean }
interface Doc {
  id: string;
  title: string;
  readiness?: string;
  content_text?: string;
  current_revision?: { content_text?: string; revision_number?: number } | null;
  // Draft workflow: the open working draft (staged next version, not yet live) + the revision list
  // flagged live/draft, so the Builder can show a "Working draft vN · live vM" banner (atlas).
  draft_revision_id?: string | null;
  revisions?: RevInfo[];
  // What project context the writer grounded the last generation on (atlas #401).
  grounding?: { specs?: number; code?: number; issues?: number } | null;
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

export function BuilderSpec({ owner, repo, slug, docId, refreshTick, annotate: annotateProp, onAnnotateChange }: { owner?: string; repo?: string; slug?: string; docId?: string; refreshTick?: number; annotate?: boolean; onAnnotateChange?: (v: boolean) => void }) {
  // Workspace mode: a repo-less (workspace-level) spec, read via /workspaces/{slug}/documents/{id}.
  // Repo-only extras (structure-lint, line comments, span annotations) have no workspace route, so
  // they're skipped here and the body renders as plain read-only markdown.
  const wsMode = Boolean(slug) && (!owner || !repo);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [loading, setLoading] = useState(false);
  const [lint, setLint] = useState<Lint | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);   // bump to refetch after publish/discard
  const [draftBody, setDraftBody] = useState<string | null>(null);  // the open draft's content (WIP)
  const [draftBusy, setDraftBusy] = useState(false);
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
    const url = wsMode ? `/workspaces/${slug}/documents/${docId}` : `/repos/${owner}/${repo}/documents/${docId}`;
    apiFetch<Doc>(url)
      .then((d) => { if (!cancelled) setDoc(d); })
      .catch(() => { if (!cancelled) setDoc(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo, slug, wsMode, docId, refreshTick, reloadNonce]);

  // Draft workflow (repo-bound specs): when a draft is open, load its content so the Spec tab shows the
  // work-in-progress (not the frozen live version). Publish/Discard are the only mutations here.
  useEffect(() => {
    const draftId = doc?.draft_revision_id;
    if (!draftId || wsMode || !owner || !repo || !docId) { setDraftBody(null); return; }
    let cancelled = false;
    apiFetch<{ content_text?: string }>(`/repos/${owner}/${repo}/documents/${docId}/revisions/${draftId}`)
      .then((r) => { if (!cancelled) setDraftBody((r.content_text || '').trim()); })
      .catch(() => { if (!cancelled) setDraftBody(null); });
    return () => { cancelled = true; };
  }, [doc?.draft_revision_id, owner, repo, docId, wsMode]);

  // Structure conformance — computed on read, so it reflects live edits (not just the draft).
  // No workspace-scoped structure-lint route yet, so skip it for a repo-less spec (badge hidden).
  useEffect(() => {
    if (!docId || wsMode) { setLint(null); return; }
    let cancelled = false;
    apiFetch<Lint>(`/repos/${owner}/${repo}/documents/${docId}/structure-lint`)
      .then((l) => { if (!cancelled) setLint(l); })
      .catch(() => { if (!cancelled) setLint(null); });
    return () => { cancelled = true; };
  }, [owner, repo, wsMode, docId, refreshTick]);

  // If the doc already has line-anchored comments, open the annotate view automatically so existing
  // annotations are visible without toggling. Reset per doc; the user can still toggle back to read.
  // Line comments are repo-scoped only → skip for a repo-less spec (it renders plain read-only).
  useEffect(() => {
    setAnnotate(false);
    if (!docId || wsMode) return;
    let cancelled = false;
    apiFetch<Array<{ line_start?: number | null }>>(`/repos/${owner}/${repo}/documents/${docId}/comments`)
      .then((cs) => {
        if (!cancelled && Array.isArray(cs) && cs.some((c) => c.line_start != null)) setAnnotate(true);
      })
      .catch(() => { /* best-effort — annotate stays a manual toggle if this fails */ });
    return () => { cancelled = true; };
  }, [owner, repo, wsMode, docId]);

  if (!docId) return <div className="text-sm text-muted-foreground">Generate or pick a spec to read it here.</div>;
  if (loading && !doc) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (!doc) return <div className="text-sm text-muted-foreground">Couldn&apos;t load the spec.</div>;

  const liveBody = (doc.content_text || doc.current_revision?.content_text || '').trim();
  // Draft workflow: a repo-bound spec with an open draft shows the DRAFT content (WIP) + a banner;
  // otherwise the live version. Annotations are for the live version, so they're off in draft view.
  const hasDraft = Boolean(!wsMode && doc.draft_revision_id);
  const draftNum = doc.revisions?.find((r) => r.is_draft)?.revision_number;
  const liveNum = doc.revisions?.find((r) => r.is_live)?.revision_number
    ?? doc.current_revision?.revision_number;
  const showingDraft = hasDraft && draftBody != null;
  const body = showingDraft ? draftBody! : liveBody;

  const publishDraft = async () => {
    setDraftBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/publish`, { method: 'POST' });
      toast.success(`Published v${draftNum ?? ''} — it's now the live version.`);
      setReloadNonce((n) => n + 1);
    } catch (e: unknown) { toast.error(e instanceof Error ? e.message : 'Publish failed'); }
    finally { setDraftBusy(false); }
  };
  const discardDraft = async () => {
    setDraftBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/draft`, { method: 'DELETE' });
      toast.success('Draft discarded — the live version is unchanged.');
      setReloadNonce((n) => n + 1);
    } catch (e: unknown) { toast.error(e instanceof Error ? e.message : 'Discard failed'); }
    finally { setDraftBusy(false); }
  };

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
        {body && !onAnnotateChange && !wsMode && !showingDraft && (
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
        <Link href={wsMode ? `/workspaces/${slug}/docs/${doc.id}` : `/${owner}/${repo}/docs/${doc.id}`}
          className="shrink-0 text-xs text-primary hover:underline">
          <ExternalLink className="mr-0.5 inline h-3 w-3" />Open
        </Link>
      </div>

      {/* Draft banner (atlas — draft/publish): chat edits stage here; the live version stays frozen. */}
      {hasDraft && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs dark:border-amber-800 dark:bg-amber-950/40">
          <GitBranch className="h-3.5 w-3.5 shrink-0 text-amber-700 dark:text-amber-300" />
          <span className="font-medium text-amber-800 dark:text-amber-200">
            Working draft{draftNum ? ` v${draftNum}` : ''}
          </span>
          <span className="text-amber-700/80 dark:text-amber-300/80">
            · live is v{liveNum ?? '—'} — chat edits stage here until you publish.
          </span>
          <div className="ml-auto flex items-center gap-1.5">
            <button type="button" onClick={publishDraft} disabled={draftBusy}
              className="inline-flex items-center gap-1 rounded-md bg-primary px-2 py-1 text-xs font-medium text-primary-foreground hover:opacity-90 disabled:opacity-50">
              {draftBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Publish
            </button>
            <button type="button" onClick={discardDraft} disabled={draftBusy}
              className="inline-flex items-center gap-1 rounded-md border border-amber-300 px-2 py-1 text-xs text-amber-800 hover:bg-amber-100 disabled:opacity-50 dark:border-amber-800 dark:text-amber-200 dark:hover:bg-amber-950/60">
              <X className="h-3.5 w-3.5" /> Discard
            </button>
          </div>
        </div>
      )}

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

      {lint?.checked && !lint.conforms && (
        <div className="flex items-start gap-1.5 rounded-md border border-amber-300 bg-amber-50 px-2 py-1.5 text-xs text-amber-800 dark:border-amber-800 dark:bg-amber-950/40 dark:text-amber-200">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            Structure issues for this document type:{' '}
            <span className="font-medium">{(lint.issues?.length ? lint.issues : lint.missing).join('; ')}</span>
          </span>
        </div>
      )}

      {body ? (
        (wsMode || showingDraft) ? (
          // Repo-less spec OR the draft view: plain read-only markdown. (Annotations/line-comments are
          // repo-scoped and anchor to the LIVE revision, so they're off while viewing the draft.)
          <div className="prose prose-sm dark:prose-invert max-w-none"
            dangerouslySetInnerHTML={{ __html: renderMarkdown(body) }} />
        ) : annotate ? (
          <LineCommentsView
            owner={owner!}
            repo={repo!}
            docId={doc.id}
            content={body}
            revisionNumber={doc.current_revision?.revision_number ?? 0}
          />
        ) : (
          // Read view = the span-annotation layer (#540): existing highlight-to-issue annotations
          // show inline, and selecting text offers "Create issue from selection". Fail-open — if the
          // annotations endpoint is off it just renders the spec. Toggle "Annotate" for line comments.
          <DocAnnotationLayer owner={owner!} repo={repo!} docId={doc.id} html={renderMarkdown(body)} />
        )
      ) : (
        <div className="text-sm text-muted-foreground">
          This spec is still empty — it fills in as the writer drafts it (live drafting streams in the chat).
        </div>
      )}
    </div>
  );
}
