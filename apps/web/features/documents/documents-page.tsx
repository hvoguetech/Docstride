'use client';

/**
 * Workspace Documents (atlas #445) — the same page as a project's Specs page, scoped to the
 * workspace (/workspaces/{slug}/docs, so the workspace is always in the URL):
 *   header  — "Documents" title + one-line description, the workspace card on the right
 *             (with Change when there's more than one workspace);
 *   tabs    — Documents / Folders with counts, search, Manage access and "New document ▾" on the bar;
 *   body    — the Explorer hanging from the tab bar's rule, and on the right either the overview
 *             (counts + Needs attention, with sort), search results, or the open item IN PLACE
 *             (joined to the Explorer; ?doc= keeps it open across reloads and shared links).
 * Workspace docs have no file attachments, methodology or releases, so those parts are left out.
 */

import { useEffect, useMemo, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { KindIcon } from '@/components/artifacts/kind-icon';
import { PageHeader } from '@/components/page/page-header';
import { PageTabs } from '@/components/page/page-tabs';
import { SearchInput } from '@/components/page/search-input';
import { SplitButton } from '@/components/page/split-button';
import { InfoCard, InfoCardSkeleton } from '@/components/page/info-card';
import { ExplorerLayout, DetailPane } from '@/components/page/explorer-layout';
import { SearchResults } from '@/components/page/search-results';
import { FolderGrid, EmptyState } from '@/components/page/folder-grid';
import { ROUTES } from '@/lib/routes';
import { ManageAccessDialog } from '@/app/(app)/documents/manage-access-dialog';
import { WorkspaceShareDialog, type ShareTarget } from '@/app/(app)/documents/share-dialog';
import { DocumentsTreeView } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { DocsOverview, type SpecRow } from '@/app/(app)/[owner]/[repo]/docs/docs-overview';
import { FileText, Folder, FolderPlus, FilePlus, Plus, Loader2, Building2, Check, ShieldCheck } from 'lucide-react';
import { buildTree, type WsFolder } from './folder-tree';
import { DocumentReader } from './document-reader';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Workspace { id: string; slug: string; name?: string }
interface WsDocRow {
  id: string; title: string; folder_id: string | null; artifact_kind?: string | null;
  readiness?: string | null; is_locked?: boolean; category_name?: string | null;
  updated_at?: string | null;
}
type DocsTab = 'documents' | 'folders';

function formatRelativeDate(dateStr?: string | null) {
  if (!dateStr) return '';
  const diff = Date.now() - new Date(dateStr).getTime();
  const plural = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'} ago`;
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return plural(mins, 'min');
  const hours = Math.floor(mins / 60);
  if (hours < 24) return plural(hours, 'hour');
  const days = Math.floor(hours / 24);
  if (days < 7) return plural(days, 'day');
  if (days < 30) return plural(Math.floor(days / 7), 'week');
  return new Date(dateStr).toLocaleDateString();
}

export function DocumentsPage({ slug, initialDocId = null }: {
  slug: string; initialDocId?: string | null;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const searchParams = useSearchParams();

  const [wsList, setWsList] = useState<Workspace[] | null>(null);
  const [isManager, setIsManager] = useState(false);
  const [folderOpen, setFolderOpen] = useState(false);
  const [folderName, setFolderName] = useState('');
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);
  const [query, setQuery] = useState('');
  const [explorerHidden, setExplorerHidden] = useState(false);

  // Tab + open item, mirrored in the address (?tab=folders, ?doc=<id>) like the Specs page.
  const tabParam = searchParams?.get('tab');
  const [tab, setTabState] = useState<DocsTab>('documents');
  useEffect(() => { setTabState(tabParam === 'folders' ? 'folders' : 'documents'); }, [tabParam]);
  const docParam = searchParams?.get('doc') ?? null;
  const [selectedDocId, setSelectedDocId] = useState<string | null>(initialDocId);
  useEffect(() => { setSelectedDocId(docParam ?? initialDocId); }, [docParam, initialDocId]);

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((r) => { if (!cancelled) setWsList(r?.workspaces ?? []); })
      .catch(() => { if (!cancelled) setWsList([]); });
    // Manager probe: GET /doc-grants is owner/admin-only → success means we can manage access.
    apiFetch(`/workspaces/${slug}/doc-grants`)
      .then(() => { if (!cancelled) setIsManager(true); })
      .catch(() => { if (!cancelled) setIsManager(false); });
    return () => { cancelled = true; };
  }, [slug]);

  // Same queries (and cache entries) the workspace tree has always used.
  const { data: docsResp, isLoading: docsLoading, error: docsError } = useApiQuery<{ documents: WsDocRow[] }>(
    ['ws-docs', slug], `/workspaces/${slug}/documents`);
  const { data: folders, isLoading: foldersLoading, error: foldersError } = useApiQuery<WsFolder[]>(
    ['ws-folders', slug], `/workspaces/${slug}/folders`);
  const loading = docsLoading || foldersLoading;

  const docs = useMemo(() => docsResp?.documents ?? [], [docsResp]);
  const tree = useMemo(() => buildTree(folders ?? [], docs), [folders, docs]);
  const treeDocuments = useMemo(
    () => docs.map((d) => ({ id: d.id, title: d.title, folderId: d.folder_id ?? null, artifactKind: d.artifact_kind ?? 'markdown' })),
    [docs],
  );
  // Readable folder paths ("docs / guides") and direct document counts, for search results + Folders tab.
  const folderPath = useMemo(() => {
    const byId = new Map((folders ?? []).map((f) => [f.id, f]));
    const out = new Map<string, string>();
    const pathOf = (id: string, seen = new Set<string>()): string => {
      if (out.has(id)) return out.get(id)!;
      const f = byId.get(id);
      if (!f || seen.has(id)) return '';
      seen.add(id);
      const parent = f.parent_id ? pathOf(f.parent_id, seen) : '';
      const p = parent ? `${parent} / ${f.name}` : f.name;
      out.set(id, p);
      return p;
    };
    (folders ?? []).forEach((f) => pathOf(f.id));
    return out;
  }, [folders]);
  const docsPerFolder = useMemo(() => {
    const m = new Map<string, number>();
    docs.forEach((d) => { if (d.folder_id) m.set(d.folder_id, (m.get(d.folder_id) ?? 0) + 1); });
    return m;
  }, [docs]);

  // Overview (same component as the Specs page): specs feed the readiness counts + Needs attention;
  // diagrams, data models, mockups and drawings are counted beside them.
  const specRows: SpecRow[] = useMemo(
    () => docs
      .filter((d) => !d.artifact_kind || d.artifact_kind === 'markdown')
      .map((d) => ({
        id: d.id, title: d.title, readiness: d.readiness || 'draft', is_locked: !!d.is_locked,
        ac_met: 0, ac_total: 0, quality_aggregate: null, updated_at: d.updated_at ?? null,
      })),
    [docs],
  );
  const diagramCount = docs.length - specRows.length;
  const docTypes = useMemo(
    () => Object.fromEntries(docs.map((d) => [d.id, d.category_name ?? null])) as Record<string, string | null>,
    [docs],
  );

  const q = query.trim().toLowerCase();
  const matchingDocs = q ? docs.filter((d) => d.title.toLowerCase().includes(q)) : [];
  const visibleFolders = (folders ?? [])
    .filter((f) => !q || (folderPath.get(f.id) ?? f.name).toLowerCase().includes(q))
    .sort((a, b) => (folderPath.get(a.id) ?? a.name).localeCompare(folderPath.get(b.id) ?? b.name));
  const docOpen = !!selectedDocId && !q;

  const setUrl = (mutate: (u: URL) => void, push: boolean) => {
    try {
      const url = new URL(window.location.href);
      mutate(url);
      if (url.search === window.location.search) return;
      const next = url.pathname + url.search;
      if (push) window.history.pushState(null, '', next);
      else window.history.replaceState(null, '', next);
    } catch { /* ignore */ }
  };
  const openDoc = (id: string) => {
    setSelectedDocId(id);
    setQuery('');
    setTabState('documents');
    setUrl((u) => { u.searchParams.set('doc', id); u.searchParams.delete('tab'); }, true);
  };
  const closeDoc = () => {
    // The deep-link route (/docs/{id}) carries the item in the path — go back to the plain page.
    if (initialDocId) { router.push(ROUTES.workspace.docs(slug)); return; }
    setSelectedDocId(null);
    setUrl((u) => u.searchParams.delete('doc'), true);
  };
  const setTab = (next: DocsTab) => {
    setTabState(next);
    setUrl((u) => { if (next === 'documents') u.searchParams.delete('tab'); else u.searchParams.set('tab', next); }, false);
  };

  const switchWorkspace = (s: string) => {
    if (typeof window !== 'undefined') localStorage.setItem(ACTIVE_WS_KEY, s);
    router.push(ROUTES.workspace.docs(s));
  };
  const openNewDocument = () => router.push('/builder?new=workspace');
  const openNewFolder = () => { setFolderName(''); setDialogError(null); setFolderOpen(true); };

  const createFolder = async () => {
    const name = folderName.trim();
    if (!name) return;
    setBusy(true); setDialogError(null);
    try {
      await apiFetch(`/workspaces/${slug}/folders`, {
        method: 'POST', body: JSON.stringify({ name, parent_id: null }),
      });
      setFolderOpen(false); setFolderName('');
      qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
    } catch (e: unknown) {
      setDialogError((e as Error)?.message || 'Failed to create folder');
    } finally {
      setBusy(false);
    }
  };

  const workspace = wsList?.find((w) => w.slug === slug);
  const tabs = [
    { key: 'documents' as const, label: 'Documents', icon: FileText, count: docs.length },
    { key: 'folders' as const, label: 'Folders', icon: Folder, count: (folders ?? []).length },
  ];
  const searchPlaceholder = tab === 'folders' ? 'Search folders…' : 'Search documents…';

  return (
    // Same frame as a project page (the project layout's px-4 py-6), so everything lines up with Specs.
    <div className="container mx-auto px-4 py-6">
      <div className="space-y-6">
        {/* Header: title + the workspace card */}
        <PageHeader
          icon={FileText}
          title="Documents"
          description="Workspace knowledge — documents and folders, independent of projects."
          actions={
            wsList === null ? (
              <InfoCardSkeleton className="w-64" />
            ) : (
              <InfoCard
                icon={Building2}
                label="Workspace"
                action={wsList.length > 1 ? (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="outline" size="sm" className="ml-2 h-8">Change</Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-56">
                      <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">
                        Workspace
                      </DropdownMenuLabel>
                      {wsList.map((w) => (
                        <DropdownMenuItem
                          key={w.id}
                          onClick={() => { if (w.slug !== slug) switchWorkspace(w.slug); }}
                          className="justify-between gap-2"
                        >
                          <span className="truncate">{w.name || w.slug}</span>
                          {w.slug === slug && <Check className="h-4 w-4 shrink-0" />}
                        </DropdownMenuItem>
                      ))}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ) : undefined}
              >
                {workspace?.name || slug}
              </InfoCard>
            )
          }
        />

        {/* Tabs (Documents / Folders) with search + actions on the same bar */}
        <PageTabs
          tabs={tabs}
          value={tab}
          // Clicking "Documents" again while an item is open goes back to the overview.
          onSelect={(key) => (key === 'documents' && tab === 'documents' && selectedDocId ? closeDoc() : setTab(key))}
          ariaLabel="Documents and folders"
          idPrefix="ws-docs"
          showCounts={!loading}
          actions={
            <>
              <SearchInput value={query} onChange={setQuery} placeholder={searchPlaceholder} className="w-64 lg:w-72" />
              {isManager && (
                <ManageAccessDialog slug={slug}>
                  <Button variant="outline" size="sm" className="h-8">
                    <ShieldCheck className="mr-2 h-4 w-4" />
                    Manage access
                  </Button>
                </ManageAccessDialog>
              )}
              <SplitButton
                label="New document"
                icon={Plus}
                onClick={openNewDocument}
                items={[
                  { key: 'new-document', label: 'New document', icon: FilePlus, onClick: openNewDocument },
                  { key: 'new-folder', label: 'New folder', icon: FolderPlus, onClick: openNewFolder },
                ]}
              />
            </>
          }
        />

        {/* Loading state */}
        {loading && (
          <div className="!mt-0 flex gap-6">
            <aside className="w-64 shrink-0">
              <Card className="rounded-t-none border-t-0">
                <CardContent className="space-y-3 p-3">
                  <Skeleton className="h-6 w-full" />
                  <Skeleton className="h-6 w-5/6" />
                  <Skeleton className="h-6 w-4/6" />
                  <Skeleton className="h-6 w-3/4" />
                </CardContent>
              </Card>
            </aside>
            <div className="min-w-0 flex-1 space-y-4 pt-6">
              <Skeleton className="h-8 w-72" />
              <Skeleton className="h-40 w-full" />
            </div>
          </div>
        )}

        {(docsError || foldersError) && !loading && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 p-3">
            <p className="text-sm text-destructive">
              Could not load documents. {(docsError || foldersError)?.message}
            </p>
          </div>
        )}

        {!loading && (
          // !mt-0: the panel starts right on the tab bar's rule, so the Explorer card can hang from it.
          <div id="ws-docs-tabpanel" role="tabpanel" aria-labelledby={`ws-docs-tab-${tab}`} className="!mt-0">
            {tab === 'documents' && (
              <ExplorerLayout
                open={docOpen}
                explorerHidden={explorerHidden}
                explorer={
                  <DocumentsTreeView
                    folders={tree}
                    documents={treeDocuments}
                    files={[]}
                    owner={slug}
                    repo={slug}
                    linkBase={ROUTES.workspace.docs(slug)}
                    readOnly
                    headerIcons
                    hideFooterActions
                    folderClickToggles
                    activeDocId={selectedDocId}
                    onSelectDoc={openDoc}
                    onShareDoc={isManager ? (id, title) => setShareTarget({ kind: 'document', id, title }) : undefined}
                    onShareFolder={isManager ? (id, name) => setShareTarget({ kind: 'folder', id, title: name }) : undefined}
                  />
                }
              >
                {q ? (
                  <SearchResults
                    query={query}
                    noun={['document', 'documents']}
                    onClear={() => setQuery('')}
                    results={matchingDocs.map((d) => ({
                      id: d.id,
                      icon: <KindIcon kind={d.artifact_kind} className="h-4 w-4 shrink-0 text-primary" />,
                      title: d.title,
                      subtitle: d.folder_id ? folderPath.get(d.folder_id) ?? 'Folder' : 'No folder',
                      meta: formatRelativeDate(d.updated_at),
                      onSelect: () => openDoc(d.id),
                    }))}
                  />
                ) : selectedDocId ? (
                  /* The item itself, joined to the Explorer — same pane as the Specs page */
                  <DetailPane explorerHidden={explorerHidden}>
                    <DocumentReader
                      key={selectedDocId}
                      slug={slug}
                      docId={selectedDocId}
                      explorerOpen={!explorerHidden}
                      onToggleExplorer={() => setExplorerHidden((v) => !v)}
                    />
                  </DetailPane>
                ) : (
                  <DocsOverview
                    owner={slug}
                    repo={slug}
                    rows={specRows}
                    releaseEnabled={false}
                    diagramCount={diagramCount}
                    docTypes={docTypes}
                    onOpenDoc={openDoc}
                  />
                )}
              </ExplorerLayout>
            )}

            {tab === 'folders' && (
              visibleFolders.length === 0 ? (
                <EmptyState
                  icon={Folder}
                  text={q ? 'No folders match your search.' : 'No folders yet.'}
                  action={!q && (
                    <Button variant="outline" size="sm" onClick={openNewFolder}>
                      <FolderPlus className="mr-2 h-4 w-4" />
                      New folder
                    </Button>
                  )}
                />
              ) : (
                <FolderGrid
                  folders={visibleFolders.map((f) => {
                    const n = docsPerFolder.get(f.id) ?? 0;
                    const path = folderPath.get(f.id) ?? f.name;
                    return {
                      id: f.id,
                      name: f.name,
                      subtitle: `${path !== f.name ? `${path} · ` : ''}${n} ${n === 1 ? 'document' : 'documents'}`,
                    };
                  })}
                />
              )
            )}
          </div>
        )}
      </div>

      <WorkspaceShareDialog slug={slug} target={shareTarget} onClose={() => setShareTarget(null)} />

      <Dialog open={folderOpen} onOpenChange={(o) => { if (!o) { setFolderOpen(false); setDialogError(null); } }}>
        <DialogContent>
          <DialogHeader><DialogTitle>New folder</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label htmlFor="ws-folder-name">Folder name</Label>
              <Input
                id="ws-folder-name"
                value={folderName}
                onChange={(e) => setFolderName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !busy) createFolder(); }}
                placeholder="e.g. Architecture"
                autoFocus
              />
            </div>
            {dialogError && <p className="text-sm text-destructive">{dialogError}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setFolderOpen(false)} disabled={busy}>Cancel</Button>
              <Button onClick={createFolder} disabled={busy || !folderName.trim()}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
