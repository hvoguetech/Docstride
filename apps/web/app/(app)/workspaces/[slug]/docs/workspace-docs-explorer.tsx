'use client';

/**
 * Workspace Documents master-detail (atlas #445) — tree left, document right, in ONE workspace-scoped
 * page (/workspaces/{slug}/docs, so the workspace is always in the URL). Selecting a document swaps
 * the right pane in place with a READ-ONLY preview (state, no URL redirect); `initialDocId`
 * deep-links a doc pre-selected, and the preview's "Open" hands off to the full DocumentView.
 * The toolbar carries the actions the old /documents hub had — workspace switch, new folder,
 * upload, new document — so nothing was lost when /documents became a redirect here.
 *
 * Permissions: tree management (new folder/doc, upload, rename, move, delete) follows workspace
 * MEMBERSHIP, which is what the folder/document/file endpoints actually gate on. Sharing (doc-space
 * grants) stays owner/admin-only. Gating everything on the owner/admin probe is what made the tree
 * look stripped for ordinary editors.
 */

import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { ScrollText, Plus, Upload, Loader2, Table, LayoutGrid, FolderTree, BookOpen, FolderPlus, SquareKanban } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';
import { DocumentsListing } from './documents-listing';
import { DocPreviewPane } from './doc-preview-pane';
import { seedGettingStartedDocs } from '@/lib/getting-started-docs';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { NewDocumentDialog } from '../types/new-document-dialog';
import { DocumentTabsBar, useActiveDocumentTabKind, useDocumentTabPanelProps, useHasDocumentTabs } from './document-tabs';
import { DocumentsWelcome } from './documents-welcome';
import { TAB_STRIP_HEADER } from '@/components/documents/editor-tabs';
import { openAsk } from '@/lib/ask-events';
import { useApiQuery } from '@/lib/api-query';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Workspace { id: string; slug: string; name?: string }

export function WorkspaceDocsExplorer({ slug, initialDocId = null }: {
  slug: string; initialDocId?: string | null;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const { prompt, node: dialogNode } = useDialogs();
  const tabPanel = useDocumentTabPanelProps();
  const hasTabs = useHasDocumentTabs();
  // An empty "New tab" (from the tab bar's +) shows the welcome screen instead of the list.
  const isNewTab = useActiveDocumentTabKind() === 'new';
  const [selectedId, setSelectedId] = useState<string | null>(initialDocId);
  // Browse mode (table / cards / board-by-stage / tree). A deep-linked doc starts in tree (master-detail).
  const [view, setView] = useState<'table' | 'cards' | 'board' | 'tree'>(initialDocId ? 'tree' : 'table');
  useEffect(() => {
    if (initialDocId) return;
    try { const v = localStorage.getItem('settings.docsView'); if (v === 'table' || v === 'cards' || v === 'board' || v === 'tree') setView(v); } catch { /* ignore */ }
  }, [initialDocId]);
  const changeView = (v: 'table' | 'cards' | 'board' | 'tree') => {
    setView(v);
    try { localStorage.setItem('settings.docsView', v); } catch { /* ignore */ }
  };
  // Tree mode is master-detail: a click SELECTS (right pane previews it, URL unchanged). The
  // table/cards modes stay browse-and-go — a click there opens the canonical DocumentView.
  // The selection is remembered per workspace, so coming back to the list (e.g. after "Open in
  // Editor", or from the Documents tab) shows the same document instead of an empty preview.
  const selectionKey = `documents-tree-selection:ws:${slug}`;
  const selectDoc = (id: string | null) => {
    setSelectedId(id || null);
    try { if (id) localStorage.setItem(selectionKey, id); else localStorage.removeItem(selectionKey); } catch { /* ignore */ }
  };
  // Restore it once the workspace's document list is in (the same cached query the tree uses), and
  // only if that document still exists — a deleted one is forgotten instead of failing to load.
  const { data: wsDocs } = useApiQuery<{ documents: { id: string }[] }>(['ws-docs', slug], `/workspaces/${slug}/documents`);
  const restoredFor = useRef<string | null>(null);
  useEffect(() => {
    if (initialDocId || !wsDocs || restoredFor.current === slug) return;
    restoredFor.current = slug;
    let saved: string | null = null;
    try { saved = localStorage.getItem(selectionKey); } catch { /* ignore */ }
    if (!saved) return;
    if ((wsDocs.documents ?? []).some((d) => d.id === saved)) setSelectedId(saved);
    else { try { localStorage.removeItem(selectionKey); } catch { /* ignore */ } }
  }, [initialDocId, wsDocs, slug, selectionKey]);
  const openDoc = (id: string) => router.push(`/workspaces/${slug}/docs/${id}`);
  const [wsList, setWsList] = useState<Workspace[]>([]);
  const [isManager, setIsManager] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [seeding, setSeeding] = useState(false);
  // Listing total — only used by the fallback header; inside the tabs shell the "Documents" tab shows
  // the count (from the same workspace list the Folders tree draws, so it's right in every view).
  const [meta, setMeta] = useState<{ total: number } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Add the getting-started guides (a set of ready-made docs that explain the editor) to this
  // workspace, then open the first one. Safe to run twice — it skips titles that already exist.
  const addGettingStarted = async () => {
    setSeeding(true);
    try {
      const id = await seedGettingStartedDocs(slug);
      qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
      qc.invalidateQueries({ queryKey: ['ws-files', slug] });
      toast.success('Added the getting-started guides');
      if (id) openDoc(id);
    } catch (e: unknown) {
      toast.error((e as Error)?.message || 'Could not add the guides');
    } finally {
      setSeeding(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((r) => { if (!cancelled) setWsList(r?.workspaces ?? []); })
      .catch(() => { if (!cancelled) setWsList([]); });
    // Manager probe: GET /doc-grants is owner/admin-only → success means we can manage SHARING.
    // It is deliberately NOT the gate for folder/document/file CRUD (see the header note).
    apiFetch(`/workspaces/${slug}/doc-grants`)
      .then(() => { if (!cancelled) setIsManager(true); })
      .catch(() => { if (!cancelled) setIsManager(false); });
    return () => { cancelled = true; };
  }, [slug]);

  // The folder/document/file endpoints gate on workspace membership (or an FGA docs_editor grant),
  // not on owner/admin — so the tree's management affordances follow membership too. `/workspaces`
  // lists the workspaces you own or belong to; a rare non-member (support client) who slips through
  // gets an honest 403 toast instead of a silently featureless tree.
  const isMember = wsList.some((w) => w.slug === slug);
  const canManage = isMember || isManager;

  // "New document" now opens the type-picker dialog (Types redesign): pick a type from the active
  // set (its starred default preselected) and see what the doc starts with, then create. The doc is
  // created "Untitled …" and named in the editor.
  const [newDocOpen, setNewDocOpen] = useState(false);
  const [newDocType, setNewDocType] = useState<string | null>(null);   // preselected type (welcome quick picks)
  const newDocument = (type?: string) => { setNewDocType(type ?? null); setNewDocOpen(true); };
  const onDocCreated = (id: string) => {
    qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
    openDoc(id);
  };

  const createRootFolder = async () => {
    const name = await prompt({ title: 'New folder', label: 'Folder name', confirmText: 'Create' });
    if (!name) return;
    setCreatingFolder(true);
    try {
      await apiFetch(`/workspaces/${slug}/folders`, { method: 'POST', body: JSON.stringify({ name }) });
      qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
      toast.success(`Created “${name}”`);
      changeView('tree');
    } catch (e: unknown) {
      toast.error((e as Error)?.message || 'Could not create the folder');
    } finally {
      setCreatingFolder(false);
    }
  };

  const switchWorkspace = (s: string) => {
    if (typeof window !== 'undefined') localStorage.setItem(ACTIVE_WS_KEY, s);
    router.push(`/workspaces/${s}/docs`);
  };

  // Multipart upload to the workspace — apiFetch forces JSON, so use raw fetch with FormData + the
  // same auth header. Lands as a FileAsset; refresh the tree's files.
  const uploadFile = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const token = getToken();
      const res = await fetch(`${API_URL}/api/v1/workspaces/${slug}/files`, {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        body: fd,
      });
      if (!res.ok) {
        let detail = `Upload failed (${res.status})`;
        try { detail = (await res.json()).detail || detail; } catch { /* ignore */ }
        throw new Error(detail);
      }
      toast.success(`Uploaded ${file.name}`);
      qc.invalidateQueries({ queryKey: ['ws-files', slug] });
    } catch (e: unknown) {
      toast.error((e as Error)?.message || 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  const noun = 'document';
  return (
    <div className="flex h-full flex-col bg-card">
      {/* Header = tab bar: the pinned "Documents" tab (this list, with the count) + the open documents
          on the left; this list's controls on the right — view switch, the library actions as one
          connected icon group (each with a tooltip, which is also its accessible name) and the primary
          "New document". On a document, the same bar carries that document's controls instead. */}
      <TooltipProvider delayDuration={200}>
        <div className={cn('flex shrink-0 items-stretch gap-3', hasTabs ? cn('h-11 pr-4', TAB_STRIP_HEADER) : 'h-14 border-b border-border px-4')}>
          <h1 className="sr-only">Documents</h1>
          {hasTabs ? <DocumentTabsBar /> : (
            <div className="flex min-w-0 flex-1 items-center gap-2 pl-3" aria-hidden>
              <span className="text-[18px] font-semibold tracking-tight">Documents</span>
              {meta && (
                <span className="inline-flex h-6 min-w-[24px] items-center justify-center rounded-full bg-primary/10 px-1.5 text-[12px] font-semibold tabular-nums text-primary dark:text-foreground">{meta.total}</span>
              )}
            </div>
          )}
          {!isNewTab && <div className="flex shrink-0 items-center gap-2">
            {wsList.length > 1 && (
              <select
                value={slug}
                onChange={(e) => switchWorkspace(e.target.value)}
                className="h-8 rounded-md border bg-background px-2 text-sm"
                aria-label="Active workspace"
              >
                {wsList.map((w) => <option key={w.id} value={w.slug}>{w.name || w.slug}</option>)}
              </select>
            )}
            {/* Inset well: a pressed-in track with the current view as a raised white button. */}
            <div className="inset-well flex items-center gap-0.5 rounded-[10px] p-0.5" role="group" aria-label="View">
              {([['table', Table, 'Table'], ['cards', LayoutGrid, 'Cards'], ['board', SquareKanban, 'Board by stage'], ['tree', FolderTree, 'Folders']] as const).map(([v, Icon, t]) => (
                <Tooltip key={v}>
                  <TooltipTrigger asChild>
                    <button type="button" aria-label={t} aria-pressed={view === v} onClick={() => changeView(v)}
                      className={cn('flex h-[26px] w-7 items-center justify-center rounded-[7px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring', view === v ? 'inset-well-thumb' : 'text-muted-foreground hover:bg-card/50 hover:text-foreground')}>
                      <Icon aria-hidden className="h-3.5 w-3.5" />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">{t}</TooltipContent>
                </Tooltip>
              ))}
            </div>
            <span aria-hidden className="mx-0.5 h-5 w-px bg-foreground/15" />
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) uploadFile(f);
                e.target.value = ''; // allow re-selecting the same file
              }}
            />
            {/* One inset well, like the document header: the library actions (flat icons that rise on
                hover) ending with the primary "New document". */}
            <div role="group" aria-label="Library actions" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
              <GroupAction label="Add getting-started guides" disabled={seeding} onClick={addGettingStarted}>
                {seeding ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <BookOpen aria-hidden className="h-4 w-4" />}
              </GroupAction>
              <GroupAction label="Upload a file" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
                {uploading ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <Upload aria-hidden className="h-4 w-4" />}
              </GroupAction>
              {canManage && (
                <GroupAction label="New folder" disabled={creatingFolder} onClick={createRootFolder}>
                  {creatingFolder ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <FolderPlus aria-hidden className="h-4 w-4" />}
                </GroupAction>
              )}
              <button type="button" onClick={() => newDocument()}
                className="inline-flex h-[26px] shrink-0 items-center gap-1.5 rounded-[7px] bg-primary px-3 text-[12.5px] font-semibold text-primary-foreground shadow-[0_1px_2px_rgba(16,18,29,0.18)] outline-none transition-colors hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring">
                <Plus aria-hidden className="h-4 w-4" /> New document
              </button>
            </div>
          </div>}
        </div>
      </TooltipProvider>

      {/* The area under the header is the tab panel of the "Documents" tab (or of a New tab). */}
      <div {...tabPanel} className="flex min-h-0 flex-1 flex-col">
        {isNewTab ? (
          <DocumentsWelcome slug={slug} onNewDocument={newDocument} onAsk={openAsk} />
        ) : view === 'tree' ? (
          <div className="flex min-h-0 flex-1">
            <aside className="w-[280px] shrink-0 overflow-y-auto border-r border-border bg-card p-3">
              <WorkspaceDocsSidebar
                slug={slug}
                activeDocId={selectedId}
                onSelectDoc={selectDoc}
                onSelectRoot={() => selectDoc(null)}
                canManage={canManage}
                canShare={isManager}
              />
            </aside>
            {selectedId ? (
              <DocPreviewPane key={selectedId} slug={slug} docId={selectedId} />
            ) : (
              <div className="flex min-w-0 flex-1 items-center justify-center bg-background text-center text-sm text-muted-foreground">
                <div>
                  <ScrollText className="mx-auto h-8 w-8 opacity-40" />
                  <p className="mt-3">Select a {noun} from the tree to preview it.</p>
                </div>
              </div>
            )}
          </div>
        ) : (
          <DocumentsListing slug={slug} view={view} onOpen={openDoc} onMeta={setMeta} />
        )}
      </div>
      <NewDocumentDialog
        slug={slug}
        open={newDocOpen}
        onOpenChange={setNewDocOpen}
        contextName={wsList.find((w) => w.slug === slug)?.name || slug}
        onCreated={onDocCreated}
        initialType={newDocType}
      />
      {dialogNode}
    </div>
  );
}

/** One icon button in the header's inset-well action group (flat; rises on hover). The tooltip shows its
 * name on hover / focus; the same text is its accessible name. */
function GroupAction({ label, children, ...props }: { label: string; children: ReactNode } & ComponentProps<'button'>) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          className="inset-well-item grid h-[26px] w-[30px] shrink-0 place-items-center rounded-[7px] text-foreground outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
          {...props}
        >
          {children}
        </button>
      </TooltipTrigger>
      <TooltipContent side="bottom">{label}</TooltipContent>
    </Tooltip>
  );
}
