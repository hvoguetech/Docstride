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

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { DocumentEditor } from './document-editor';
import { SpecQuestionsPanel } from './spec-questions-panel';
import { SpecLinkedIssuesPanel } from './spec-linked-issues-panel';
import { SpecCoveragePanel } from './spec-coverage-panel';
import { SpecAgentPane } from './spec-agent-pane';
import { TransferOwnerDialog } from './transfer-owner-dialog';
import { DocPresenceBar } from './doc-presence-bar';
import { ShareDialog } from './share-dialog';
import { SpecReferences } from './spec-references';
import { Loader2, FileText, Target, MoreHorizontal, UserCog, Sparkles, GitBranch, Check, X } from 'lucide-react';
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
  is_live?: boolean;
  is_draft?: boolean;
}

interface ApiDocument {
  id: string;
  title: string;
  folder_id: string | null;
  folder_name?: string | null;
  author_id: string;
  current_revision?: ApiRevision | null;
  draft_revision_id?: string | null;   // open working draft (staged next version), null when none
  revisions?: ApiRevision[];
  is_locked?: boolean;
  locked_by_username?: string | null;
  locked_at?: string | null;
  lock_reason?: string | null;
  review_status?: string | null;
  readiness?: string | null;
  workspace_id?: string | null;
  collaboration_mode?: string | null;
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
    collaborationMode: d.collaboration_mode ?? 'async',
    createdAt: d.created_at,
    updatedAt: d.updated_at,
    revisions,
  };
}

export function RepoDocSurface({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const [transferOpen, setTransferOpen] = useState(false);  // Transfer owner, opened from the More menu

  // Spec Agent side rail — chat that proposes diffs you Apply as revisions (parity with the repo doc
  // page; remembered open/closed). Ported so the workspace Documents surface has the agent too.
  const [agentOpen, setAgentOpen] = useState(true);
  useEffect(() => { try { setAgentOpen(window.localStorage.getItem('spec-agent-open') !== '0'); } catch { /* ignore */ } }, []);
  const toggleAgent = () => setAgentOpen((v) => {
    const n = !v;
    try { window.localStorage.setItem('spec-agent-open', n ? '1' : '0'); } catch { /* ignore */ }
    return n;
  });

  const { data: apiDoc, isLoading: loading, refetch: refetchDoc } = useApiQuery<ApiDocument>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );
  const { data: currentUser } = useApiQuery<any>(queryKeys.auth.me(), '/auth/me');
  const document = apiDoc ? mapApiDocument(apiDoc, docId) : null;

  // Draft workflow (atlas): the Spec Agent stages Apply into a draft. Show a banner + Publish/Discard,
  // and render the DRAFT content in the editor (WIP) while one is open. The agent pane still diffs its
  // proposals against the LIVE version (what the VM writer grounds on), so its base is unchanged.
  const draftRevId = apiDoc?.draft_revision_id ?? null;
  const draftRev = apiDoc?.revisions?.find((r) => r.is_draft);
  const liveNum = apiDoc?.revisions?.find((r) => r.is_live)?.revision_number
    ?? apiDoc?.current_revision?.revision_number;
  const [draftContent, setDraftContent] = useState<string | null>(null);
  const [draftBusy, setDraftBusy] = useState(false);

  useEffect(() => {
    if (!draftRevId) { setDraftContent(null); return; }
    let cancelled = false;
    apiFetch<{ content_text?: string; content?: string }>(`/repos/${owner}/${repo}/documents/${docId}/revisions/${draftRevId}`)
      .then((r) => { if (!cancelled) setDraftContent(r.content_text || r.content || ''); })
      .catch(() => { if (!cancelled) setDraftContent(null); });
    return () => { cancelled = true; };
  }, [draftRevId, owner, repo, docId]);

  const publishDraft = async () => {
    setDraftBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/publish`, { method: 'POST' });
      toast.success(`Published v${draftRev?.revision_number ?? ''} — it's now the live version.`);
      refetchDoc();
    } catch (e: unknown) { toast.error(e instanceof Error ? e.message : 'Publish failed'); }
    finally { setDraftBusy(false); }
  };
  const discardDraft = async () => {
    setDraftBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${docId}/draft`, { method: 'DELETE' });
      toast.success('Draft discarded — the live version is unchanged.');
      refetchDoc();
    } catch (e: unknown) { toast.error(e instanceof Error ? e.message : 'Discard failed'); }
    finally { setDraftBusy(false); }
  };

  // The editor shows the draft (WIP) when one is open; the agent pane keeps the LIVE content.
  const editorDocument = document && draftRevId && draftContent != null
    ? { ...document, currentRevision: { ...document.currentRevision, contentText: draftContent } }
    : document;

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
            <DropdownMenuItem asChild>
              <Link href={`/${owner}/${repo}/docs/${docId}/requirements-coverage`}>
                <Target className="h-4 w-4 mr-2" /> Coverage
              </Link>
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => setTransferOpen(true)}>
              <UserCog className="h-4 w-4 mr-2" /> Transfer owner
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <TransferOwnerDialog owner={owner} repo={repo} docId={docId} open={transferOpen} onOpenChange={setTransferOpen} showTrigger={false} />
        <div className="flex-1" />
        <DocPresenceBar owner={owner} repo={repo} docId={docId} />
        <Button
          variant={agentOpen ? 'secondary' : 'ghost'}
          size="sm"
          className="hidden h-8 shrink-0 lg:inline-flex"
          onClick={toggleAgent}
          title={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}
        >
          <Sparkles className="mr-1.5 h-4 w-4" /> Agent
        </Button>
      </div>

      <div className="flex min-h-0 flex-1">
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

        {!loading && document && (
          <>
            {/* Linked epics/issues + clarifying questions + decomposition coverage (each self-hides
                when empty / no requirement sections) — so the workspace docs surface reaches the
                same "nothing silently out of scope" parity as the repo doc page. */}
            <div className="px-1 pt-3 space-y-3 empty:hidden">
              <SpecLinkedIssuesPanel owner={owner} repo={repo} docId={docId} />
              <SpecQuestionsPanel owner={owner} repo={repo} docId={docId} />
              <SpecCoveragePanel owner={owner} repo={repo} docId={docId} docTitle={document.title} />
            </div>

            {/* Draft banner — the Spec Agent stages edits into a draft; the live version stays frozen
                until you publish. Editing below shows the draft (WIP) while one is open. */}
            {draftRevId && (
              <div className="mx-1 mt-3 flex flex-wrap items-center gap-2 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs dark:border-amber-800 dark:bg-amber-950/40">
                <GitBranch className="h-3.5 w-3.5 shrink-0 text-amber-700 dark:text-amber-300" />
                <span className="font-medium text-amber-800 dark:text-amber-200">
                  Working draft{draftRev ? ` v${draftRev.revision_number}` : ''}
                </span>
                <span className="text-amber-700/80 dark:text-amber-300/80">
                  · live is v{liveNum ?? '—'} — the Spec Agent stages edits here until you publish.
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

            <DocumentEditor
              key={`${document.currentRevision.id}:${draftRevId || 'live'}`}
              document={editorDocument!}
              owner={owner}
              repo={repo}
              user={currentUser || null}
              fullWidth
              readOnly
            />
          </>
        )}
      </div>
      {/* Spec Agent rail — parity with the repo doc page: chat proposes diffs you Apply as
          revisions; Apply refetches the doc. lg+ only, toggled from the toolbar. */}
      {document && agentOpen && (
        <aside className="hidden w-[360px] shrink-0 flex-col overflow-hidden border-l bg-background lg:flex">
          <SpecAgentPane
            owner={owner}
            repo={repo}
            docId={docId}
            currentContent={document.currentRevision.contentText}
            isLocked={!!document.isLocked}
            onApplied={() => refetchDoc()}
          />
        </aside>
      )}
      </div>
    </div>
  );
}
