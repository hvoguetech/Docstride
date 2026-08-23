'use client';

// "Spec" tab — renders the active spec's current content (markdown) read-only in the right pane,
// so you can read the drafted spec without leaving the Builder. Live drafting streams in the chat;
// this shows the saved document. Refine and revision History live in the SpecActions toolbar / chat
// commands, so they're not duplicated in this header.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { apiFetch } from '@/lib/use-api';
import { FileText, Loader2, ExternalLink, ShieldCheck, AlertTriangle, Boxes, MessageSquare, GitBranch, History, GitMerge } from 'lucide-react';
import { LineCommentsView } from '@/app/(app)/[owner]/[repo]/docs/[docId]/line-comments-view';
import { DocAnnotationLayer } from '@/app/(app)/[owner]/[repo]/docs/[docId]/doc-annotation-layer';
import { renderMarkdown } from '@/lib/render-markdown';
import { SpecHistory } from './spec-history';
import { DraftMergeDialog } from '@/components/builder/draft-merge-dialog';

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
  // The open draft's body — the workspace GET includes it so a repo-less spec can render the draft
  // without a repo revision route (repo-bound specs still fetch it via /repos/…/revisions/{id}).
  draft_revision?: { content_text?: string; revision_number?: number } | null;
  revisions?: RevInfo[];
  // The Product this spec is attached to (atlas — product-centric). null = not on a product.
  product_id?: string | null;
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

export function BuilderSpec({ owner, repo, slug, docId, refreshTick, annotate: annotateProp, onAnnotateChange, onEditInChat }: { owner?: string; repo?: string; slug?: string; docId?: string; refreshTick?: number; annotate?: boolean; onAnnotateChange?: (v: boolean) => void; onEditInChat?: () => void }) {
  // Workspace mode: a repo-less (workspace-level) spec, read via /workspaces/{slug}/documents/{id}.
  // Repo-only extras (structure-lint, line comments, span annotations) have no workspace route, so
  // they're skipped here and the body renders as plain read-only markdown.
  const wsMode = Boolean(slug) && (!owner || !repo);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [loading, setLoading] = useState(false);
  const [lint, setLint] = useState<Lint | null>(null);
  const [draftBody, setDraftBody] = useState<string | null>(null);  // the open draft's content (WIP)
  // Annotate mode (atlas #254): swap the rendered spec for the line-comment view (the "+" gutter),
  // so you can leave line-anchored comments/annotations on the spec without leaving the Builder.
  // Controllable: when the parent (SpecActions toolbar) drives it, use that; else keep local state.
  const [internalAnnotate, setInternalAnnotate] = useState(false);
  const annotate = annotateProp ?? internalAnnotate;
  const setAnnotate = onAnnotateChange ?? setInternalAnnotate;
  // Version history / diff / revert for a repo-less workspace spec (repo-bound specs get this via the
  // SpecActions toolbar). Toggled from the header; the panel renders above the body.
  const [showHistory, setShowHistory] = useState(false);
  useEffect(() => { setShowHistory(false); }, [docId]);
  // Section-level "Review & merge" of the open draft (atlas: pick-and-choose). Bumping localTick
  // re-fetches the doc after a merge so the banner + body reflect the new live version.
  const [mergeOpen, setMergeOpen] = useState(false);
  const [localTick, setLocalTick] = useState(0);
  // Attach this (workspace) spec to a Product right from the Builder — sets documents.product_id so it
  // becomes an enhance target + product-first grounding source (atlas). Products list for the picker.
  const [products, setProducts] = useState<{ id: string; name: string }[]>([]);
  const [productBusy, setProductBusy] = useState(false);
  useEffect(() => {
    if (!wsMode || !slug) { setProducts([]); return; }
    let cancelled = false;
    apiFetch<{ id: string; name: string }[]>(`/workspaces/${slug}/products`)
      .then((r) => { if (!cancelled) setProducts(Array.isArray(r) ? r : []); })
      .catch(() => { if (!cancelled) setProducts([]); });
    return () => { cancelled = true; };
  }, [wsMode, slug]);
  const attachToProduct = async (pid: string) => {
    if (!slug || !docId || !pid || productBusy) return;
    setProductBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${pid}/documents`,
        { method: 'POST', body: JSON.stringify({ document_id: docId }) });
      setDoc((d) => (d ? { ...d, product_id: pid } : d));   // optimistic
      toast.success(`Attached to ${products.find((p) => p.id === pid)?.name || 'product'}`);
    } catch (e: any) { toast.error(e?.message || 'Could not attach to the product'); }
    finally { setProductBusy(false); }
  };
  const detachFromProduct = async () => {
    if (!slug || !docId || !doc?.product_id || productBusy) return;
    setProductBusy(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${doc.product_id}/documents/${docId}`, { method: 'DELETE' });
      setDoc((d) => (d ? { ...d, product_id: null } : d));  // optimistic
      toast.success('Detached from the product');
    } catch (e: any) { toast.error(e?.message || 'Could not detach'); }
    finally { setProductBusy(false); }
  };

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
  }, [owner, repo, slug, wsMode, docId, refreshTick, localTick]);

  // Draft workflow: when a draft is open, show its content so the Spec tab shows the work-in-progress
  // (not the frozen live version). Repo-less workspace specs get the draft body inline from the GET;
  // repo-bound specs fetch it from the repo revision route. Publish/Discard live in the chat.
  useEffect(() => {
    const draftId = doc?.draft_revision_id;
    if (!draftId) { setDraftBody(null); return; }
    if (wsMode) { setDraftBody((doc?.draft_revision?.content_text || '').trim() || null); return; }
    if (!owner || !repo || !docId) { setDraftBody(null); return; }
    let cancelled = false;
    apiFetch<{ content_text?: string }>(`/repos/${owner}/${repo}/documents/${docId}/revisions/${draftId}`)
      .then((r) => { if (!cancelled) setDraftBody((r.content_text || '').trim()); })
      .catch(() => { if (!cancelled) setDraftBody(null); });
    return () => { cancelled = true; };
  }, [doc?.draft_revision_id, doc?.draft_revision?.content_text, owner, repo, docId, wsMode]);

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
  // Works for both repo-bound and repo-less specs (workspace comments carry the same line anchors).
  useEffect(() => {
    setAnnotate(false);
    if (!docId) return;
    const commentsUrl = wsMode
      ? `/workspaces/${slug}/documents/${docId}/comments`
      : `/repos/${owner}/${repo}/documents/${docId}/comments`;
    let cancelled = false;
    apiFetch<Array<{ line_start?: number | null }>>(commentsUrl)
      .then((cs) => {
        if (!cancelled && Array.isArray(cs) && cs.some((c) => c.line_start != null)) setAnnotate(true);
      })
      .catch(() => { /* best-effort — annotate stays a manual toggle if this fails */ });
    return () => { cancelled = true; };
  }, [owner, repo, slug, wsMode, docId]);

  if (!docId) return <div className="text-sm text-muted-foreground">Generate or pick a spec to read it here.</div>;
  if (loading && !doc) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (!doc) return <div className="text-sm text-muted-foreground">Couldn&apos;t load the spec.</div>;

  const liveBody = (doc.content_text || doc.current_revision?.content_text || '').trim();
  // Draft workflow: a repo-bound spec with an open draft shows the DRAFT content (WIP) + a banner;
  // otherwise the live version. Annotations are for the live version, so they're off in draft view.
  const hasDraft = Boolean(doc.draft_revision_id);
  const draftNum = doc.draft_revision?.revision_number
    ?? doc.revisions?.find((r) => r.is_draft)?.revision_number;
  const liveNum = doc.current_revision?.revision_number
    ?? doc.revisions?.find((r) => r.is_live)?.revision_number;
  const showingDraft = hasDraft && draftBody != null;
  const body = showingDraft ? draftBody! : liveBody;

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
        {body && !onAnnotateChange && !showingDraft && (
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
        {wsMode && (
          <button
            type="button"
            onClick={() => setShowHistory((v) => !v)}
            className={
              'inline-flex shrink-0 items-center gap-1 rounded-md px-1.5 py-0.5 text-xs ' +
              (showHistory ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-accent hover:text-foreground')
            }
            title="Version history, diff & revert"
          >
            <History className="h-3.5 w-3.5" /> History
          </button>
        )}
        {/* Attach this workspace spec to a Product without leaving the Builder (atlas — product-centric).
            Shows the attached product (with detach) or a picker to attach one. */}
        {wsMode && (
          doc.product_id ? (
            <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary" title="Attached product">
              <Boxes className="h-3 w-3" /> {products.find((p) => p.id === doc.product_id)?.name || 'Product'}
              <button type="button" onClick={detachFromProduct} disabled={productBusy}
                className="ml-0.5 rounded px-0.5 leading-none hover:bg-primary/20" title="Detach from product">✕</button>
            </span>
          ) : products.length > 0 ? (
            <select value="" disabled={productBusy}
              onChange={(e) => { if (e.target.value) attachToProduct(e.target.value); }}
              className="h-6 shrink-0 rounded-md border bg-background px-1.5 text-[11px] text-muted-foreground"
              title="Attach this spec to a product">
              <option value="">＋ Attach to product…</option>
              {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          ) : null
        )}
        <Link href={wsMode ? `/workspaces/${slug}/docs/${doc.id}` : `/${owner}/${repo}/docs/${doc.id}`}
          className="shrink-0 text-xs text-primary hover:underline">
          <ExternalLink className="mr-0.5 inline h-3 w-3" />Open
        </Link>
      </div>

      {/* Version history / diff / revert for a repo-less workspace spec (repo-bound specs get this in
          the SpecActions toolbar). refreshTick re-mounts it so it reflects the latest revision. */}
      {wsMode && showHistory && docId && (
        <SpecHistory key={`hist-${docId}-${refreshTick ?? 0}`} slug={slug} docId={docId}
          onEditInChat={onEditInChat} />
      )}

      {/* Draft status (atlas — draft/publish): chat edits stage into the draft; the live version stays
          frozen. Status-only here — Publish/Discard live in the chat, where you staged the edit. */}
      {hasDraft && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/40 px-3 py-1.5 text-xs">
          <GitBranch className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          <span className="font-medium">Viewing draft{draftNum ? ` v${draftNum}` : ''}</span>
          <span className="text-muted-foreground">· live is v{liveNum ?? '—'}</span>
          {slug ? (
            <button type="button" onClick={() => setMergeOpen(true)}
              className="ml-auto inline-flex items-center gap-1 rounded-md border bg-background px-2 py-1 font-medium hover:bg-accent">
              <GitMerge className="h-3.5 w-3.5" /> Review &amp; merge
            </button>
          ) : (
            <span className="text-muted-foreground">— publish it from the chat to go live.</span>
          )}
        </div>
      )}
      {mergeOpen && slug && docId && (
        <DraftMergeDialog
          workspaceSlug={slug}
          docId={docId}
          onClose={() => setMergeOpen(false)}
          onMerged={() => setLocalTick((t) => t + 1)}
        />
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
        showingDraft ? (
          // Draft view: plain read-only markdown. Annotations/line-comments anchor to the LIVE
          // revision, so they're off while viewing the draft.
          <div className="prose prose-sm dark:prose-invert max-w-none"
            dangerouslySetInnerHTML={{ __html: renderMarkdown(body) }} />
        ) : annotate ? (
          // Line-anchored comments — works for repo-bound (repo routes) and repo-less (workspace
          // routes) specs alike; LineCommentsView switches on slug.
          <LineCommentsView
            owner={owner}
            repo={repo}
            slug={slug}
            docId={doc.id}
            content={body}
            revisionNumber={doc.current_revision?.revision_number ?? 0}
          />
        ) : wsMode ? (
          // Repo-less read view: plain markdown. The span→issue annotation layer (#540) is repo-only
          // (issues belong to a repo), so it's omitted here — toggle Annotate for line comments.
          <div className="prose prose-sm dark:prose-invert max-w-none"
            dangerouslySetInnerHTML={{ __html: renderMarkdown(body) }} />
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
