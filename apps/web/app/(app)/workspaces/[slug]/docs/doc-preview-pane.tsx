'use client';

/**
 * Read-only document preview for the Documents explorer's right pane (the master-detail half that
 * had been reduced to an empty "Select a document…" placeholder).
 *
 * Deliberately NOT `DocumentReadingSurface`: that component always fetches comments + pending
 * suggestions, paints anchored-comment highlights, and opens thread popovers on click regardless of
 * its `readOnly`/`canComment` flags. A preview should be the document and nothing else — so this
 * renders the current revision's markdown through the SHARED `renderMarkdown`, exactly like the
 * hover preview in the table/cards views, and offers a single "Open" affordance that hands off to
 * the canonical DocumentView (where editing, comments and the AI rail live).
 */

import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { renderMarkdown } from '@/lib/render-markdown';
import { Button } from '@/components/ui/button';
import { Loader2, Lock, ArrowUpRight, FileText } from 'lucide-react';

interface Revision { id: string; content_html?: string | null; content_text?: string | null; revision_number?: number | null }
interface PreviewDoc {
  id: string; title: string;
  readiness?: string | null; is_locked?: boolean;
  scaffold_generated?: boolean;
  current_revision?: Revision | null;
}

const READINESS_LABEL: Record<string, string> = {
  agent_ready: 'Approved', in_review: 'In review', draft: 'Draft',
};
const readinessPill = (r?: string | null) =>
  r === 'agent_ready' ? 'pill-ok' : r === 'in_review' ? 'pill-warn' : 'pill-muted';

export function DocPreviewPane({ slug, docId }: { slug: string; docId: string }) {
  const { data: doc, isLoading, error } = useApiQuery<PreviewDoc>(
    ['ws-doc', slug, docId], `/workspaces/${slug}/documents/${docId}`,
  );

  if (isLoading) {
    return (
      <div className="flex min-w-0 flex-1 items-center justify-center gap-2 bg-background text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading document…
      </div>
    );
  }
  if (error || !doc) {
    return (
      <div className="flex min-w-0 flex-1 items-center justify-center bg-background px-6">
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">
          Couldn&apos;t load this document.
        </div>
      </div>
    );
  }

  // Same fallback chain the listing's hover preview uses, so both render identically.
  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const body = md ? renderMarkdown(md) : (html || '');
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;
  const revNum = doc.current_revision?.revision_number;

  return (
    <div className="flex min-w-0 flex-1 flex-col bg-background">
      {/* Preview header — says plainly that this is a read-only view, and how to leave it. */}
      <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border bg-card px-4">
        <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <span className="min-w-0 truncate text-[12.5px] font-medium">{doc.title || 'Untitled'}</span>
        <span className="shrink-0 text-[11.5px] text-muted-foreground">· Preview (read-only)</span>
        <div className="ml-auto flex shrink-0 items-center gap-2">
          {revNum != null && (
            <span className="font-mono text-[11.5px] text-muted-foreground">v{revNum}</span>
          )}
          <Button asChild size="sm" variant="outline" className="h-7 gap-1.5 px-2.5">
            <Link href={`/workspaces/${slug}/docs/${docId}`}>
              Open in Editor <ArrowUpRight className="h-3.5 w-3.5" />
            </Link>
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-8">
        <div className="mx-auto max-w-[820px]">
          {(readiness || doc.is_locked) && (
            <div className="mb-4 flex flex-wrap items-center gap-2">
              {readiness && <span className={`pill ${readinessPill(doc.readiness)}`}><span className="dot" />{readiness}</span>}
              {doc.is_locked && (
                <span className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[11px] text-muted-foreground">
                  <Lock className="h-3 w-3" /> Locked
                </span>
              )}
            </div>
          )}
          <div className="rounded-[16px] border border-border bg-card p-10 shadow-panel">
            <h1 className="mb-5 text-[28px] font-semibold leading-tight tracking-tight">{doc.title || 'Untitled'}</h1>
            {body ? (
              <article className="prose prose-sm max-w-none dark:prose-invert"
                dangerouslySetInnerHTML={{ __html: body }} />
            ) : (
              <p className="py-10 text-sm text-muted-foreground">
                This document has no content yet. Open it to start writing.
              </p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
