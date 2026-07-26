'use client';

import { useState, useRef } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { DocumentEditor } from './document-editor';
import { SpecQuestionsPanel } from './spec-questions-panel';
import { SpecLinkedIssuesPanel } from './spec-linked-issues-panel';
import { DocsSidebar } from '../docs-sidebar';
import { TransferOwnerDialog } from './transfer-owner-dialog';
import { ShareDialog } from './share-dialog';
import { PlanDialog } from './plan-dialog';
import { SpecAgentPane } from './spec-agent-pane';
import { SpecReferences } from './spec-references';
import { Loader2, FileText, PanelLeftClose, PanelLeftOpen, Sparkles, Rocket, Target, MoreHorizontal, UserCog, Wand2 } from 'lucide-react';
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem } from '@/components/ui/dropdown-menu';

interface ApiRevision {
  id: string;
  revision_number: number;
  editor_id: string;
  title: string;
  content_text?: string;
  content?: string;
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
  created_at: string;
  updated_at: string;
}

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

export default function DocumentPage() {
  const params = useParams<{ owner: string; repo: string; docId: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const docId = params.docId;
  const router = useRouter();
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [agentOpen, setAgentOpen] = useState(true);
  const [transferOpen, setTransferOpen] = useState(false);  // Transfer owner, opened from the More menu
  const [planOpen, setPlanOpen] = useState(false);          // Spec Planner dialog, opened from the More menu
  const [creatingRelease, setCreatingRelease] = useState(false);
  const [releaseError, setReleaseError] = useState<string | null>(null);
  const queryClient = useQueryClient();

  // Create a release FROM this spec: the backend seeds the name from the spec, attaches
  // the spec's section-linked issues as the release's scope, and links this doc as the
  // release's reference. Then jump to the new release.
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
  const [treeWidth, setTreeWidth] = useState(264);
  const [agentWidth, setAgentWidth] = useState(400);
  const dragging = useRef(false);
  const startDrag = (kind: 'tree' | 'agent') => (e: React.MouseEvent) => {
    e.preventDefault();
    dragging.current = true;
    const startX = e.clientX;
    const startTree = treeWidth, startAgent = agentWidth;
    const onMove = (ev: MouseEvent) => {
      const dx = ev.clientX - startX;
      if (kind === 'tree') setTreeWidth(Math.min(560, Math.max(180, startTree + dx)));
      else setAgentWidth(Math.min(720, Math.max(300, startAgent - dx)));
    };
    const onUp = () => {
      dragging.current = false;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.document.body.style.userSelect = '';
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.document.body.style.userSelect = 'none';
  };

  // TanStack Query so readiness-gate mutations can invalidate and refresh this doc.
  const { data: apiDoc, isLoading: loading, refetch: refetchDoc } = useApiQuery<ApiDocument>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );

  // Real logged-in user (used e.g. for the reviewer banner), not a hardcoded mock.
  const { data: currentUser } = useApiQuery<any>(queryKeys.auth.me(), '/auth/me');

  // Real API data only — a missing/invalid doc shows a not-found state (no mock fallback).
  const document = apiDoc ? mapApiDocument(apiDoc, docId) : null;

  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
    { title: document?.title || 'Loading...', isCurrentPage: true },
  ];

  return (
    <div className="relative left-1/2 right-1/2 -ml-[50vw] -mr-[50vw] w-screen -mt-6 h-[calc(100vh-7rem)] flex bg-background overflow-hidden border-t">
      {/* Left: explorer tree (collapsible). The tree's doc links navigate in-place. */}
      {sidebarOpen && (
        <>
          <aside style={{ width: treeWidth }} className="hidden md:flex flex-col shrink-0 bg-muted/10 overflow-y-auto p-3">
            <DocsSidebar owner={owner} repo={repo} activeDocId={docId} />
          </aside>
          <div onMouseDown={startDrag('tree')} className="hidden md:block w-1 shrink-0 cursor-col-resize bg-border hover:bg-primary/40 transition-colors" title="Drag to resize" />
        </>
      )}

      {/* Center: the document */}
      <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="border-b shrink-0">
          {/* Row 1: explorer toggle + breadcrumb */}
          <div className="flex items-center gap-2 px-4 pt-2 pb-1">
            <Button
              variant="ghost" size="sm" className="h-8 w-8 p-0 shrink-0"
              onClick={() => setSidebarOpen((v) => !v)}
              title={sidebarOpen ? 'Hide explorer' : 'Show explorer'}
            >
              {sidebarOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
            </Button>
            <div className="min-w-0 flex-1"><Breadcrumb items={breadcrumbs} /></div>
          </div>
          {/* Row 2: page actions — a dedicated row so they never crowd the breadcrumb */}
          {document && (
            <div className="flex flex-wrap items-center gap-2 px-4 pb-2 pl-12">
              <SpecReferences owner={owner} repo={repo} docId={docId} />
              <ShareDialog owner={owner} repo={repo} docId={docId} />
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="sm" className="h-8 shrink-0" title="More actions">
                    <MoreHorizontal className="h-4 w-4 mr-1.5" /> More
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start">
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
                  <DropdownMenuItem onClick={() => setTransferOpen(true)}>
                    <UserCog className="h-4 w-4 mr-2" /> Transfer owner
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <TransferOwnerDialog owner={owner} repo={repo} docId={docId} open={transferOpen} onOpenChange={setTransferOpen} showTrigger={false} />
              <PlanDialog owner={owner} repo={repo} docId={docId} open={planOpen} onOpenChange={setPlanOpen} onLocked={() => refetchDoc()} />
              <div className="flex-1" />
              <Button asChild variant="ghost" size="sm" className="h-8 shrink-0" title="Refine this spec in the Builder">
                <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${docId}`}>
                  <Wand2 className="h-4 w-4 mr-1.5" /> Open in Builder
                </Link>
              </Button>
              <Button
                variant={agentOpen ? 'secondary' : 'ghost'} size="sm" className="h-8 shrink-0"
                onClick={() => setAgentOpen((v) => !v)}
                title={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}
              >
                <Sparkles className="h-4 w-4 mr-1.5" /> Agent
              </Button>
            </div>
          )}
        </div>

        <div className="flex-1 overflow-y-auto">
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
              <p className="text-sm text-muted-foreground mb-4 max-w-sm">
                This document doesn&apos;t exist or may have been removed.
              </p>
              <Link href={`/${owner}/${repo}/docs`} className="text-sm rounded-md border px-3 py-1.5 hover:bg-muted transition-colors">
                Back to Documents
              </Link>
            </div>
          )}

          {!loading && document && (
            <>
              {/* Linked epics/issues + clarifying questions surface here (each self-hides when
                  empty) so they're visible without opening the on-demand Document Info panel. */}
              <div className="px-4 pt-3 space-y-3 empty:hidden">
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

      {/* Right: Spec Agent (collapsible) */}
      {agentOpen && !loading && document && (
        <div onMouseDown={startDrag('agent')} className="hidden lg:block w-1 shrink-0 cursor-col-resize bg-border hover:bg-primary/40 transition-colors" title="Drag to resize" />
      )}
      {agentOpen && !loading && document && (
        <aside style={{ width: agentWidth }} className="hidden lg:flex flex-col shrink-0 border-l bg-background overflow-hidden">
          <SpecAgentPane
            owner={owner}
            repo={repo}
            docId={docId}
            currentContent={document.currentRevision.contentText}
            isLocked={!!document.isLocked}
            onApplied={() => queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) })}
          />
        </aside>
      )}
    </div>
  );
}
