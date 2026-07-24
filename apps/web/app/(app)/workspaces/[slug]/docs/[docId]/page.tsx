'use client';

/**
 * Workspace doc-view — a read-only reader for repo-less, workspace-level specs (atlas #401 Phase 2b).
 *
 * Specs born intent-first in the Builder live at the workspace scope (workspace_id set, no
 * repository). The full repo docs editor is repo-keyed end to end, so this is a deliberately
 * minimal reader: it fetches GET /workspaces/{slug}/documents/{docId} and renders the current
 * revision's HTML. Editing/refine/build still require a home project (Phase 3 late-binds one).
 */

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { ArrowLeft, ScrollText, Loader2, Lock } from 'lucide-react';

interface Revision {
  id: string;
  revision_number?: number;
  content_html?: string;
  content_text?: string;
  created_at?: string;
}

interface WorkspaceDoc {
  id: string;
  title: string;
  readiness?: string | null;
  is_locked?: boolean;
  updated_at?: string | null;
  current_revision?: Revision | null;
}

const READINESS_LABEL: Record<string, string> = {
  agent_ready: 'Approved',
  in_review: 'In review',
  draft: 'Draft',
};

export default function WorkspaceDocPage() {
  const params = useParams<{ slug: string; docId: string }>();
  const { slug, docId } = params;
  const [doc, setDoc] = useState<WorkspaceDoc | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!slug || !docId) return;
    let cancelled = false;
    setLoading(true);
    apiFetch<WorkspaceDoc>(`/workspaces/${slug}/documents/${docId}`)
      .then((d) => { if (!cancelled) { setDoc(d); setError(null); } })
      .catch((e: any) => { if (!cancelled) setError(e?.message || 'Could not load this spec'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [slug, docId]);

  const html = doc?.current_revision?.content_html?.trim();
  const readiness = doc?.readiness ? (READINESS_LABEL[doc.readiness] ?? doc.readiness) : null;

  return (
    <div className="mx-auto max-w-3xl px-4 py-6">
      <div className="mb-4 flex items-center gap-2">
        <Button asChild size="sm" variant="ghost" className="gap-1.5 -ml-2">
          <Link href="/builder"><ArrowLeft className="h-4 w-4" /> Builder</Link>
        </Button>
        <span className="ml-auto inline-flex items-center gap-1.5 rounded-full bg-muted px-2.5 py-1 text-xs text-muted-foreground">
          <ScrollText className="h-3 w-3" /> Workspace spec · read-only
        </span>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading spec…
        </div>
      ) : error ? (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-4 py-6 text-sm text-destructive">
          {error}
        </div>
      ) : doc ? (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight">{doc.title || 'Untitled spec'}</h1>
            {readiness && <Badge variant="secondary">{readiness}</Badge>}
            {doc.is_locked && (
              <Badge variant="outline" className="gap-1"><Lock className="h-3 w-3" /> Locked</Badge>
            )}
          </div>
          {html ? (
            <article
              className="prose prose-sm max-w-none dark:prose-invert"
              dangerouslySetInnerHTML={{ __html: html }}
            />
          ) : (
            <p className="py-12 text-sm text-muted-foreground">
              This spec has no content yet. It’s still being drafted — check back once the run completes.
            </p>
          )}
          <p className="mt-8 border-t pt-4 text-xs text-muted-foreground">
            This is a workspace-level spec with no project attached. Editing, refining, and building
            happen once it’s bound to a project.
          </p>
        </>
      ) : null}
    </div>
  );
}
