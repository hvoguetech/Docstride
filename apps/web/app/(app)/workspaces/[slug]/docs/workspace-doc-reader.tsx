'use client';

/**
 * Right-pane spec reader for the workspace Documents master-detail (atlas #445). Fetches
 * GET /workspaces/{slug}/documents/{docId} and renders the current revision's HTML read-only.
 * Rendered in place by WorkspaceDocsExplorer — selecting a doc in the tree swaps this pane without
 * a URL change. (Repo is secondary; there's no "attach to a project" action — refine in the Builder.)
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/render-markdown';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Loader2, Lock, PenLine } from 'lucide-react';
import { ApprovalStageBadge } from '@/components/approvals/approval-stage-badge';
import { RepoDocSurface } from '@/app/(app)/[owner]/[repo]/docs/[docId]/repo-doc-surface';
import { SpecParticipantsPanel } from '@/app/(app)/[owner]/[repo]/docs/[docId]/spec-participants-panel';

interface Revision { id: string; content_html?: string; content_text?: string }
interface WorkspaceDoc {
  id: string; title: string; readiness?: string | null; is_locked?: boolean;
  scaffold_generated?: boolean;   // seeded by the product scaffold (vs human-authored)
  // owner/repo are set for repo-bound docs (null for repo-less specs) — atlas #449.
  repository_id?: string | null; owner?: string | null; repo?: string | null;
  current_revision?: Revision | null;
}

const READINESS_LABEL: Record<string, string> = {
  agent_ready: 'Approved', in_review: 'In review', draft: 'Draft',
};

export function WorkspaceDocReader({ slug, docId }: { slug: string; docId: string }) {
  const [doc, setDoc] = useState<WorkspaceDoc | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!slug || !docId) return;
    let cancelled = false;
    setLoading(true); setDoc(null); setError(null);
    apiFetch<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`)
      .then((d) => { if (!cancelled) setDoc(d); })
      .catch((e: any) => { if (!cancelled) setError(e?.message || 'Could not load this spec'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId]);

  if (loading) {
    return (
      <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading spec…
      </div>
    );
  }
  if (error) {
    return <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">{error}</div>;
  }
  if (!doc) return null;

  // Repo-bound docs get FULL project-board parity by reusing the repo doc surface (atlas #449):
  // References · Share · More{Plan/Coverage/Release/Transfer} + the editor's Review/readiness, ⋯ menu
  // (Sections · Info · Version history · Lock · Promote), and Comments — all scoped to owner/repo.
  if (doc.owner && doc.repo) {
    return (
      <div className="h-full">
        <RepoDocSurface owner={doc.owner} repo={doc.repo} docId={docId} />
      </div>
    );
  }

  // Repo-less specs stay on the minimal reader + "Attach to a project" (repo-keyed actions can't run
  // without a project). Spec-writer / workspace drafts store MARKDOWN in content_text (content_html is empty), so render
  // it through the SHARED renderMarkdown (not ReactMarkdown) so specs render identically to the Builder
  // Spec tab + repo editor — incl. the FR/AC reflow (each requirement on its own line) and cross-links.
  // Fall back to stored HTML for docs that only have that.
  const md = doc.current_revision?.content_text?.trim();
  const html = doc.current_revision?.content_html?.trim();
  const readiness = doc.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;

  return (
    <div className="max-w-3xl">
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <h1 className="t-h1">{doc.title || 'Untitled spec'}</h1>
        {readiness && <Badge variant="secondary">{readiness}</Badge>}
        {doc.is_locked && <Badge variant="outline" className="gap-1"><Lock className="h-3 w-3" /> Locked</Badge>}
        {doc.scaffold_generated && <Badge variant="outline" title="Seeded by the product scaffold — safe-regen never overwrites your edits">Generated</Badge>}
        {/* At-a-glance approval-workflow stage (atlas #681) — renders only when a run exists. */}
        <ApprovalStageBadge slug={slug} docId={docId} />
        {/* Open this spec in the Builder to refine it via chat (atlas #446). */}
        <Button asChild size="sm" variant="outline" className="ml-auto h-8 gap-1.5">
          <Link href={`/builder?ws=${slug}&doc=${docId}`}><PenLine className="h-3.5 w-3.5" /> Open in Builder</Link>
        </Button>
      </div>
      {md ? (
        <article className="prose prose-sm max-w-none dark:prose-invert"
          dangerouslySetInnerHTML={{ __html: renderMarkdown(md) }} />
      ) : html ? (
        <article className="prose prose-sm max-w-none dark:prose-invert" dangerouslySetInnerHTML={{ __html: html }} />
      ) : (
        <p className="py-12 text-sm text-muted-foreground">
          This spec has no content yet. It’s still being drafted — check back once the run completes.
        </p>
      )}

      <div className="mt-8">
        <SpecParticipantsPanel slug={slug} docId={docId} title={doc.title} />
      </div>
    </div>
  );
}
