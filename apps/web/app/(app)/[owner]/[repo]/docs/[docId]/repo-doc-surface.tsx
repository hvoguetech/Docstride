'use client';

/**
 * RepoDocSurface (atlas #449) — the repo-keyed doc experience (actions toolbar + full editor)
 * extracted so it can be re-hosted OUTSIDE the /{owner}/{repo}/docs/{docId} route. The project doc
 * page keeps its own tree+breadcrumb chrome; this renders just the content area: the actions
 * toolbar (References · Share · More{Plan/Coverage/Release/Transfer} · Open in Builder) plus the
 * DocumentEditor, which itself carries the Review/readiness dropdown, the ⋯ menu
 * (Sections · Info · Version history · Lock · Promote to workspace), and Comments.
 *
 * The workspace Documents page mounts this for repo-bound docs so it gets full project-board parity
 * by REUSING these components (scoped to the doc's owner/repo), not reimplementing them. Repo-less
 * specs never mount this — they stay on the minimal reader + "Attach to a project" path.
 */

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Button } from '@/components/ui/button';
import { DocumentEditor } from './document-editor';
import { SpecQuestionsPanel } from './spec-questions-panel';
import { SpecLinkedIssuesPanel } from './spec-linked-issues-panel';
import { TransferOwnerDialog } from './transfer-owner-dialog';
import { ShareDialog } from './share-dialog';
import { PlanDialog } from './plan-dialog';
import { SpecReferences } from './spec-references';
import { Loader2, FileText, Sparkles, Rocket, Target, MoreHorizontal, UserCog, Wand2 } from 'lucide-react';
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem } from '@/components/ui/dropdown-menu';
import { useQueryClient } from '@tanstack/react-query';
import { ArtifactDocument } from '@/components/artifacts/artifact-document';
import { isVisualKind } from '@/lib/editors/registry';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';

interface ApiRevision {
  id: string;
  revision_number: number;
  editor_id: string;
  title: string;
  content_text?: string;
  content?: string;
  content_json?: unknown;
  summary: string;
  created_at: string;
}

interface ApiDocument {
  id: string;
  title: string;
  folder_id: string | null;
  folder_name?: string | null;
  author_id: string;
  current_revision?: ApiRevision | null;
  revisions?: ApiRevision[];
  is_locked?: boolean;
  locked_by_username?: string | null;
  locked_at?: string | null;
  lock_reason?: string | null;
  review_status?: string | null;
  readiness?: string | null;
  workspace_id?: string | null;
  artifact_kind?: string | null;
  created_at: string;
  updated_at: string;
}

// Mirror of the /{owner}/{repo}/docs/{docId} page mapping so DocumentEditor receives the exact
// camelCase shape it expects. Kept local (not imported from a page.tsx) so this stays standalone.
function mapApiDocument(d: ApiDocument, docId: string) {
  const currentRevision = d.current_revision
    ? {
        id: d.current_revision.id,
        revisionNumber: d.current_revision.revision_number,
        editorId: d.current_revision.editor_id,
        title: d.current_revision.title || d.title,
        contentText: d.current_revision.content_text || d.current_revision.content || '',
        summary: d.current_revision.summary || '',
        createdAt: d.current_revision.created_at,
      }
    : {
        id: 'rev-0',
        revisionNumber: 0,
        editorId: d.author_id || 'unknown',
        title: d.title,
        contentText: '',
        summary: '',
        createdAt: d.created_at,
      };

  const revisions = (d.revisions || []).map((r) => ({
    id: r.id,
    revisionNumber: r.revision_number,
    editorId: r.editor_id,
    editor: { username: r.editor_id || 'unknown', avatarUrl: null },
    title: r.title || d.title,
    content: r.content_text || r.content || '',
    summary: r.summary || '',
    createdAt: r.created_at,
  }));

  return {
    id: d.id || docId,
    title: d.title,
    folderId: d.folder_id || null,
    folderName: d.folder_name || null,
    workspaceId: d.workspace_id ?? null,
    author: { username: d.author_id || 'unknown', avatarUrl: null },
    currentRevision,
    isLocked: d.is_locked ?? false,
    lockedByUsername: d.locked_by_username ?? null,
    lockedAt: d.locked_at ?? null,
    lockReason: d.lock_reason ?? null,
    reviewStatus: d.review_status ?? null,
    readiness: d.readiness ?? 'draft',
    createdAt: d.created_at,
    updatedAt: d.updated_at,
    revisions,
  };
}

export function RepoDocSurface({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const router = useRouter();
  const [transferOpen, setTransferOpen] = useState(false);  // Transfer owner, opened from the More menu
  const [planOpen, setPlanOpen] = useState(false);          // Spec Planner dialog, opened from the More menu
  const [creatingRelease, setCreatingRelease] = useState(false);
  const [releaseError, setReleaseError] = useState<string | null>(null);

  // Create a release FROM this spec: the backend seeds the name from the spec, attaches the spec's
  // section-linked issues as the release's scope, links this doc, then we jump to the new release.
  const createReleaseFromSpec = async () => {
    if (creatingRelease) return;
    setCreatingRelease(true);
    setReleaseError(null);
    try {
      const rel = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/releases`, {
        method: 'POST',
        body: JSON.stringify({ spec_document_id: docId }),
      });
      router.push(`/${owner}/${repo}/releases/${rel.id}`);
    } catch (e: any) {
      setReleaseError(e?.message || 'Failed to create release from spec');
      setCreatingRelease(false);
    }
  };

  const { data: apiDoc, isLoading: loading, refetch: refetchDoc } = useApiQuery<ApiDocument>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );
  const { data: currentUser } = useApiQuery<any>(queryKeys.auth.me(), '/auth/me');
  const document = apiDoc ? mapApiDocument(apiDoc, docId) : null;
  const queryClient = useQueryClient();
  // Typed artifacts (mermaid/datamodel/mockup/excalidraw) get their visual editor instead of the spec editor.
  const artifactKind = ARTIFACT_EDITORS_ENABLED && apiDoc && isVisualKind(apiDoc.artifact_kind) ? apiDoc.artifact_kind : null;

  return (
    <div className="flex h-full flex-col">
      {/* Actions toolbar — mirrors the project doc page so the workspace surface reaches full parity. */}
      <div className="flex items-center gap-1.5 border-b px-1 pb-3">
        <SpecReferences owner={owner} repo={repo} docId={docId} />
        <ShareDialog owner={owner} repo={repo} docId={docId} />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className="h-8 shrink-0" title="More actions">
              <MoreHorizontal className="h-4 w-4 mr-1.5" /> More
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {!artifactKind && (<>
            <DropdownMenuItem onClick={() => setPlanOpen(true)}>
              <Sparkles className="h-4 w-4 mr-2" /> Plan issues…
            </DropdownMenuItem>
            <DropdownMenuItem asChild>
              <Link href={`/${owner}/${repo}/docs/${docId}/requirements-coverage`}>
                <Target className="h-4 w-4 mr-2" /> Coverage
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem onClick={createReleaseFromSpec} disabled={creatingRelease} title={releaseError || 'Create a release from this spec (attaches its section-linked issues)'}>
              {creatingRelease ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Rocket className="h-4 w-4 mr-2" />} Release from spec
            </DropdownMenuItem>
            </>)}
            <DropdownMenuItem onClick={() => setTransferOpen(true)}>
              <UserCog className="h-4 w-4 mr-2" /> Transfer owner
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <TransferOwnerDialog owner={owner} repo={repo} docId={docId} open={transferOpen} onOpenChange={setTransferOpen} showTrigger={false} />
        <PlanDialog owner={owner} repo={repo} docId={docId} open={planOpen} onOpenChange={setPlanOpen} onLocked={() => refetchDoc()} />
        {!artifactKind && (
        <Button asChild variant="ghost" size="sm" className="ml-auto h-8 shrink-0" title="Refine this spec in the Builder">
          <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${docId}`}>
            <Wand2 className="h-4 w-4 mr-1.5" /> Open in Builder
          </Link>
        </Button>
        )}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loading && (
          <div className="flex items-center justify-center py-12">
            <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
          </div>
        )}

        {!loading && !document && (
          <div className="px-4 py-16 flex flex-col items-center text-center">
            <div className="h-14 w-14 rounded-full bg-muted flex items-center justify-center mb-4">
              <FileText className="h-7 w-7 text-muted-foreground" />
            </div>
            <h2 className="text-lg font-semibold mb-1">Document not found</h2>
            <p className="text-sm text-muted-foreground max-w-sm">
              This document doesn&apos;t exist or may have been removed.
            </p>
          </div>
        )}

        {!loading && document && artifactKind && apiDoc && (
          <ArtifactDocument
            key={apiDoc.current_revision?.id || 'new'}
            owner={owner}
            repo={repo}
            docId={docId}
            kind={artifactKind}
            title={document.title}
            currentRevision={apiDoc.current_revision ? {
              id: apiDoc.current_revision.id,
              revision_number: apiDoc.current_revision.revision_number,
              content_json: apiDoc.current_revision.content_json,
            } : null}
            isLocked={!!document.isLocked}
            lockedBy={document.lockedByUsername}
            onSaved={() => { void refetchDoc(); queryClient.invalidateQueries({ queryKey: queryKeys.docs.all(owner, repo) }); }}
          />
        )}

        {!loading && document && !artifactKind && (
          <>
            {/* Linked epics/issues + clarifying questions (each self-hides when empty). */}
            <div className="px-1 pt-3 space-y-3 empty:hidden">
              <SpecLinkedIssuesPanel owner={owner} repo={repo} docId={docId} />
              <SpecQuestionsPanel owner={owner} repo={repo} docId={docId} />
            </div>
            <DocumentEditor
              key={document.currentRevision.id}
              document={document}
              owner={owner}
              repo={repo}
              user={currentUser || null}
              fullWidth
            />
          </>
        )}
      </div>
    </div>
  );
}
