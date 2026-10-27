'use client';

/**
 * DocWorkspace — the document experience of /{owner}/{repo}/docs/{docId} (actions toolbar, the
 * governance panels, the spec editor or a visual artifact editor, and the Spec Agent rail),
 * extracted so the Specs page can show a spec in place, to the right of its Explorer, instead of
 * navigating away. The doc page renders it unchanged next to its own explorer + breadcrumb row.
 *
 * Renders two siblings (the document column + the agent rail) — mount it inside a flex row.
 */

import { useState, useEffect, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { KindIcon } from '@/components/artifacts/kind-icon';
import { DocumentEditor } from './document-editor';
import { SpecQuestionsPanel } from './spec-questions-panel';
import { SpecReviewPanel } from './spec-review-panel';
import { SpecCoveragePanel } from './spec-coverage-panel';
import { DocumentPropertiesPanel } from './document-properties-panel';
import { DocumentGovernancePanel } from './document-governance-panel';
import { AcAttributionPanel } from './ac-attribution-panel';
import { SpecLinkedIssuesPanel } from './spec-linked-issues-panel';
import { TransferOwnerDialog } from './transfer-owner-dialog';
import { ShareDialog } from './share-dialog';
import { PlanDialog } from './plan-dialog';
import { SpecReferences } from './spec-references';
import { SpecAgentPane } from './spec-agent-pane';
import { ArtifactDocument } from '@/components/artifacts/artifact-document';
import { isVisualKind } from '@/lib/editors/registry';
import { ARTIFACT_EDITORS_ENABLED } from '@/lib/editors/feature-flag';
import { Loader2, FileText, Sparkles, Rocket, Target, MoreHorizontal, UserCog, Wand2, PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen } from 'lucide-react';
import { DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator } from '@/components/ui/dropdown-menu';
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from '@/components/ui/dialog';
import { Tags, ShieldCheck, ScanSearch, X, type LucideIcon } from 'lucide-react';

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

// A button (icon + name) that opens one of the spec's panels — rendered as-is, its card is the
// dialog's surface — in a dialog. The panel mounts only while open, so it loads on demand.
function PanelDialog({ label, icon: Icon, children }: { label: string; icon: LucideIcon; children: ReactNode }) {
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" className="h-8 gap-1.5 shrink-0">
          <Icon className="h-4 w-4 text-indigo-500" />
          {label}
        </Button>
      </DialogTrigger>
      <DialogContent
        className="max-w-2xl gap-0 border-0 bg-transparent p-0 shadow-none"
        aria-describedby={undefined}
      >
        <DialogTitle className="sr-only">{label}</DialogTitle>
        <div className="relative">
          <div className="max-h-[85vh] overflow-y-auto rounded-lg">{children}</div>
          <DialogClose asChild>
            <Button
              variant="outline"
              size="sm"
              className="absolute -right-3 -top-3 h-7 w-7 rounded-full bg-background p-0 shadow"
              aria-label={`Close ${label}`}
            >
              <X className="h-4 w-4" />
            </Button>
          </DialogClose>
        </div>
      </DialogContent>
    </Dialog>
  );
}

// Row 1 of the doc view: explorer toggle + breadcrumb. Used by the doc page and by the Specs page
// (when a spec is opened in place) so both look the same. The toggle hides whichever Explorer is
// beside it.
export function DocHeaderRow({
  owner,
  repo,
  docId,
  explorerOpen,
  onToggleExplorer,
  variant = 'breadcrumb',
  className,
}: {
  owner: string;
  repo: string;
  docId: string;
  explorerOpen: boolean;
  onToggleExplorer: () => void;
  // 'breadcrumb' (the doc page) or 'title' — just the item's name, no path.
  variant?: 'breadcrumb' | 'title';
  className?: string;
}) {
  // Same query (and cache entry) as DocWorkspace — only the title (and kind) is needed here.
  const { data: apiDoc } = useApiQuery<{ title?: string; artifact_kind?: string | null }>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );
  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
    { title: apiDoc?.title || 'Loading...', isCurrentPage: true },
  ];
  return (
    <div className={cn('flex items-center gap-2 px-4 pt-2 pb-1', className)}>
      <IconTooltip label={explorerOpen ? 'Hide explorer' : 'Show explorer'}>
        <Button
          variant="ghost" size="sm" className="h-8 w-8 p-0 shrink-0"
          onClick={onToggleExplorer}
          aria-label={explorerOpen ? 'Hide explorer' : 'Show explorer'}
        >
          {explorerOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
        </Button>
      </IconTooltip>
      {variant === 'title' ? (
        <h2 className="flex min-w-0 flex-1 items-center gap-2 text-base font-semibold">
          <KindIcon kind={apiDoc?.artifact_kind} className="h-4 w-4 shrink-0 text-primary" />
          <span className="truncate" title={apiDoc?.title}>{apiDoc?.title || 'Loading...'}</span>
        </h2>
      ) : (
        <div className="min-w-0 flex-1"><Breadcrumb items={breadcrumbs} /></div>
      )}
    </div>
  );
}

export function DocWorkspace({
  owner,
  repo,
  docId,
  header,
  actionsClassName = 'px-4 pb-2 pl-12',
  agentClassName = 'w-[380px]',
  inlineHeader = false,
  compactHeader = false,
  panelDialogs = false,
  compactMeta = false,
  hideTitle = false,
  hideDetails = false,
  directEdit = false,
  agentDefaultOpen = true,
  agentStorageKey = 'spec-agent-open',
  agentRail = true,
}: {
  owner: string;
  repo: string;
  docId: string;
  // Row rendered above the actions toolbar (the doc page: explorer toggle + breadcrumb).
  header?: ReactNode;
  actionsClassName?: string;
  agentClassName?: string;
  // One-row header: `header` on the left, References / Share / More as icons (with tooltips) on the
  // right, then a Spec Agent show/hide icon; Open in Builder lives in the More menu. The doc page keeps the two-row layout (default).
  inlineHeader?: boolean;
  // With inlineHeader: a lower row with smaller (28px) icon buttons and 14px icons.
  compactHeader?: boolean;
  // Show the spec's content first; Properties, Retention & Legal Hold and AI review become buttons
  // (icon + name) below it, each opening its full section in a dialog. The other panels (linked
  // issues, coverage, AC attribution, questions — shown only when they have something) follow.
  // Specs only — visual items have no such panels.
  panelDialogs?: boolean;
  // Smaller version / last-updated / Review lines row under the spec title (see DocumentEditor).
  compactMeta?: boolean;
  // Content only — no title / version / Review lines block above a spec (see DocumentEditor), and no
  // name / kind / version bar above a visual item (its Lock / History / Save move into this header).
  hideTitle?: boolean;
  // Content only below it too: no spec details row / readiness card (see DocumentEditor), no
  // Properties / Retention & Legal Hold / AI review buttons and no other spec panels. Hidden for
  // now on the Documents editor; drop the prop to show them again.
  hideDetails?: boolean;
  // Specs open straight in the editor (see DocumentEditor directEdit); their Preview / Lock /
  // History / Save go into this header. Needs inlineHeader.
  directEdit?: boolean;
  // Spec Agent rail: open or closed until the user picks, then their choice is remembered under
  // `agentStorageKey` (the Specs page uses its own key, closed by default).
  agentDefaultOpen?: boolean;
  agentStorageKey?: string;
  // false: no Spec Agent rail and no show/hide toggle for it (the Documents editor has its own
  // assistant on the right instead).
  agentRail?: boolean;
}) {
  const router = useRouter();
  const [transferOpen, setTransferOpen] = useState(false);  // Transfer owner, opened from the More menu
  // Where a visual item's Lock / History / Save go when its own title bar is hidden (hideTitle).
  const [artifactActionsSlot, setArtifactActionsSlot] = useState<HTMLDivElement | null>(null);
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
  // TanStack Query so readiness-gate mutations can invalidate and refresh this doc.
  const { data: apiDoc, isLoading: loading, refetch: refetchDoc } = useApiQuery<ApiDocument>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );

  // Real logged-in user (used e.g. for the reviewer banner), not a hardcoded mock.
  const { data: currentUser } = useApiQuery<any>(queryKeys.auth.me(), '/auth/me');

  // Spec Agent side rail — chat that proposes diffs you Apply as revisions (default open, remembered).
  const [agentOpen, setAgentOpen] = useState(agentDefaultOpen);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(agentStorageKey);
      setAgentOpen(saved === null ? agentDefaultOpen : saved !== '0');
    } catch { /* ignore */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const toggleAgent = () => setAgentOpen((v) => {
    const n = !v;
    try { window.localStorage.setItem(agentStorageKey, n ? '1' : '0'); } catch { /* ignore */ }
    return n;
  });

  // Real API data only — a missing/invalid doc shows a not-found state (no mock fallback).
  const document = apiDoc ? mapApiDocument(apiDoc, docId) : null;
  // Typed artifacts: diagrams / data models / mockups / drawings open in their own editor and are
  // not specs, so spec-only actions and panels are hidden for them.
  const artifactKind = ARTIFACT_EDITORS_ENABLED && apiDoc && isVisualKind(apiDoc.artifact_kind) ? apiDoc.artifact_kind : null;


  // Spec-only panels (each self-hides when empty); placed above or below the editor below.
  const specPanels = document && !artifactKind ? (
    <>
      <SpecLinkedIssuesPanel owner={owner} repo={repo} docId={docId} />
      <DocumentPropertiesPanel owner={owner} repo={repo} docId={docId} />
      <DocumentGovernancePanel owner={owner} repo={repo} docId={docId} />
      <SpecCoveragePanel owner={owner} repo={repo} docId={docId} docTitle={document.title} onPlanIssues={() => setPlanOpen(true)} />
      <AcAttributionPanel owner={owner} repo={repo} docId={docId} />
      <SpecQuestionsPanel owner={owner} repo={repo} docId={docId} />
      <SpecReviewPanel owner={owner} repo={repo} docId={docId} />
    </>
  ) : null;
  const otherSpecPanels = document && !artifactKind ? (
    <>
      <SpecLinkedIssuesPanel owner={owner} repo={repo} docId={docId} />
      <SpecCoveragePanel owner={owner} repo={repo} docId={docId} docTitle={document.title} onPlanIssues={() => setPlanOpen(true)} />
      <AcAttributionPanel owner={owner} repo={repo} docId={docId} />
      <SpecQuestionsPanel owner={owner} repo={repo} docId={docId} />
    </>
  ) : null;

  return (
    <>
      {/* Center: the document */}
      <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="border-b shrink-0">
          {inlineHeader ? (
            /* One row: the caller's header (e.g. title) on the left, compact actions on the right */
            <div className={cn('flex items-center gap-2 pr-3', compactHeader ? 'py-1' : 'py-1.5')}>
              <div className="min-w-0 flex-1">{header}</div>
              {document && (
                <div
                  className={cn(
                    'flex shrink-0 items-center gap-1',
                    // Smaller icon buttons (References / Share / More, and a visual item's Lock /
                    // History / Save) without threading a size prop through each of them.
                    // (Labelled buttons opt out with data-wide.)
                    compactHeader && '[&_button:not([data-wide])]:h-7 [&_button:not([data-wide])]:w-7 [&_button_svg]:h-3.5 [&_button_svg]:w-3.5',
                  )}
                >
                  {hideTitle && (artifactKind || directEdit) && <div ref={setArtifactActionsSlot} className="flex items-center" />}
                  <SpecReferences owner={owner} repo={repo} docId={docId} iconOnly />
                  <ShareDialog owner={owner} repo={repo} docId={docId} iconOnly />
                  <DropdownMenu>
                    <IconTooltip label="More actions">
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="sm" className="h-8 w-8 shrink-0 p-0" aria-label="More actions">
                          <MoreHorizontal className="h-4 w-4" />
                        </Button>
                      </DropdownMenuTrigger>
                    </IconTooltip>
                    <DropdownMenuContent align="end">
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
                      {!artifactKind && (<>
                      <DropdownMenuSeparator />
                      <DropdownMenuItem asChild>
                        <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${docId}`}>
                          <Wand2 className="h-4 w-4 mr-2" /> Open in Builder
                        </Link>
                      </DropdownMenuItem>
                      </>)}
                    </DropdownMenuContent>
                  </DropdownMenu>
                  {/* Spec Agent rail toggle — mirrors the explorer toggle on the left */}
                  {!artifactKind && agentRail && (
                    <IconTooltip label={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="hidden lg:inline-flex h-8 w-8 shrink-0 p-0"
                        onClick={toggleAgent}
                        aria-label={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}
                        aria-pressed={agentOpen}
                      >
                        {agentOpen ? <PanelRightClose className="h-4 w-4" /> : <PanelRightOpen className="h-4 w-4" />}
                      </Button>
                    </IconTooltip>
                  )}
                  <TransferOwnerDialog owner={owner} repo={repo} docId={docId} open={transferOpen} onOpenChange={setTransferOpen} showTrigger={false} />
                  <PlanDialog owner={owner} repo={repo} docId={docId} open={planOpen} onOpenChange={setPlanOpen} onLocked={() => refetchDoc()} />
                </div>
              )}
            </div>
          ) : (
            <>
            {header}
            {/* Row 2: page actions — a dedicated row so they never crowd the breadcrumb */}
            {document && (
              <div className={cn('flex flex-wrap items-center gap-2', actionsClassName)}>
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
                <div className="flex-1" />
                {!artifactKind && (<>
                <Button
                  variant={agentOpen ? 'secondary' : 'ghost'} size="sm" className="hidden lg:inline-flex h-8 shrink-0"
                  onClick={toggleAgent}
                  title={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}
                >
                  <Sparkles className="h-4 w-4 mr-1.5" /> Agent
                </Button>
                <Button asChild variant="ghost" size="sm" className="h-8 shrink-0" title="Refine this spec in the Builder">
                  <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${docId}`}>
                    <Wand2 className="h-4 w-4 mr-1.5" /> Open in Builder
                  </Link>
                </Button>
                </>)}
              </div>
            )}
            </>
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
              hideTitle={hideTitle}
              actionsSlot={inlineHeader ? artifactActionsSlot : null}
            />
          )}

          {!loading && document && !artifactKind && (
            <>
              {/* Linked epics/issues, properties, retention & legal hold, coverage, questions and AI
                  review (each self-hides when empty): above the document on the doc page. With
                  `panelDialogs` (the Specs page) the document comes first and Properties, Retention &
                  Legal Hold and AI review become buttons below it that open each in a dialog. */}
              {!panelDialogs && !hideDetails && (
                <div className="px-4 pt-3 space-y-3 empty:hidden">
                  {specPanels}
                </div>
              )}
              <DocumentEditor
                // directEdit keeps the editor mounted across its own saves (cursor + scroll stay).
                key={directEdit ? document.id : document.currentRevision.id}
                document={document}
                owner={owner}
                repo={repo}
                user={currentUser || null}
                fullWidth
                compactMeta={compactMeta}
                hideTitle={hideTitle}
                hideDetails={hideDetails}
                directEdit={directEdit && inlineHeader}
                actionsSlot={inlineHeader ? artifactActionsSlot : null}
              />
              {panelDialogs && !hideDetails && (
                <div className="px-4 pt-2 pb-6 space-y-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <PanelDialog label="Properties" icon={Tags}>
                      <DocumentPropertiesPanel owner={owner} repo={repo} docId={docId} />
                    </PanelDialog>
                    <PanelDialog label="Retention & Legal Hold" icon={ShieldCheck}>
                      <DocumentGovernancePanel owner={owner} repo={repo} docId={docId} />
                    </PanelDialog>
                    <PanelDialog label="AI review" icon={ScanSearch}>
                      <SpecReviewPanel owner={owner} repo={repo} docId={docId} />
                    </PanelDialog>
                  </div>
                  {otherSpecPanels}
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Right: Spec Agent — chat that proposes diffs you Apply as revisions (atlas — Spec Workspace) */}
      {document && agentRail && agentOpen && !artifactKind && (
        <aside className={cn('hidden lg:flex shrink-0 flex-col border-l bg-background overflow-hidden', agentClassName)}>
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
    </>
  );
}
