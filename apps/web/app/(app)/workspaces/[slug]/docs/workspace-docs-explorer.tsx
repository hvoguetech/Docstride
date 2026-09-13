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

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { ScrollText, Plus, Upload, Loader2, Table, LayoutGrid, FolderTree, BookOpen, FolderPlus } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';
import { DocumentsListing } from './documents-listing';
import { DocPreviewPane } from './doc-preview-pane';
import { seedGettingStartedDocs } from '@/lib/getting-started-docs';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { NewDocumentDialog } from '../types/new-document-dialog';
import type { ProductDocsScope } from './docs-scope';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Workspace { id: string; slug: string; name?: string }

export type { ProductDocsScope };

export function WorkspaceDocsExplorer({ slug, initialDocId = null, product }: {
  slug: string; initialDocId?: string | null; product?: ProductDocsScope;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const isProduct = !!product;
  const { prompt, node: dialogNode } = useDialogs();
  const [selectedId, setSelectedId] = useState<string | null>(initialDocId);
  // Browse mode (the design's table / cards / tree). A deep-linked doc — or the product Specs tab,
  // whose whole point is the two-pane list+preview — starts in tree (master-detail).
  const [view, setView] = useState<'table' | 'cards' | 'tree'>(initialDocId || isProduct ? 'tree' : 'table');
  useEffect(() => {
    if (initialDocId || isProduct) return;   // product mode always starts (and stays defaulting) on tree
    try { const v = localStorage.getItem('settings.docsView'); if (v === 'table' || v === 'cards' || v === 'tree') setView(v); } catch { /* ignore */ }
  }, [initialDocId, isProduct]);
  const changeView = (v: 'table' | 'cards' | 'tree') => {
    setView(v);
    if (!isProduct) { try { localStorage.setItem('settings.docsView', v); } catch { /* ignore */ } }
  };
  // Tree mode is master-detail: a click SELECTS (right pane previews it, URL unchanged). The
  // table/cards modes stay browse-and-go — a click there opens the canonical DocumentView.
  const selectDoc = (id: string) => setSelectedId(id || null);
  const openDoc = (id: string) => router.push(`/workspaces/${slug}/docs/${id}`);
  const [wsList, setWsList] = useState<Workspace[]>([]);
  const [isManager, setIsManager] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [seeding, setSeeding] = useState(false);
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
  // created "Untitled …" and named in the editor. Product mode homes it on the product + its folder.
  const [newDocOpen, setNewDocOpen] = useState(false);
  const onDocCreated = (id: string) => {
    qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
    openDoc(id);
  };

  const createRootFolder = async () => {
    const name = await prompt({ title: 'New folder', label: 'Folder name', confirmText: 'Create' });
    if (!name) return;
    setCreatingFolder(true);
    try {
      // Product mode nests the folder under the product's Documents folder (so it inherits product_id);
      // workspace mode creates a top-level library folder.
      const body = isProduct ? { name, parent_id: product!.rootFolderId } : { name };
      await apiFetch(`/workspaces/${slug}/folders`, { method: 'POST', body: JSON.stringify(body) });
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
  // same auth header. Lands as a FileAsset; refresh the tree's files. Product mode homes it in the
  // product's Documents folder (+ product_id) so it shows in the product tree, not the workspace root.
  const uploadFile = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      if (isProduct && product!.rootFolderId) fd.append('folder_id', product!.rootFolderId);
      if (isProduct) fd.append('product_id', product!.productId);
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

  const noun = isProduct ? 'spec' : 'document';
  return (
    <div className="flex h-full flex-col bg-card">
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-7 pb-4 pt-6">
        <div className="min-w-0">
          <div className="text-[20px] font-semibold tracking-tight">{isProduct ? 'Specs' : 'Documents'}</div>
          {view !== 'tree' && meta ? (
            <div className="mt-1 text-[13px] text-muted-foreground">
              {meta.total} {noun}{meta.total === 1 ? '' : 's'}
            </div>
          ) : (
            <div className="mt-1 text-[13px] text-muted-foreground">
              {isProduct
                ? `${product!.productName} — this product’s specs & documents.`
                : 'Workspace knowledge — specs, standards & research.'}
            </div>
          )}
        </div>
        {!isProduct && wsList.length > 1 && (
          <select
            value={slug}
            onChange={(e) => switchWorkspace(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
            aria-label="Active workspace"
          >
            {wsList.map((w) => <option key={w.id} value={w.slug}>{w.name || w.slug}</option>)}
          </select>
        )}
        <div className="ml-auto flex items-center gap-2">
          <div className="flex items-center gap-0.5 rounded-[9px] bg-muted/60 p-0.5">
            {([['table', Table, 'Table'], ['cards', LayoutGrid, 'Cards'], ['tree', FolderTree, 'Folders']] as const).map(([v, Icon, t]) => (
              <button key={v} title={t} onClick={() => changeView(v)}
                className={cn('flex h-7 w-7 items-center justify-center rounded-[6px] transition-colors', view === v ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}>
                <Icon className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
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
          {!isProduct && (
            <Button variant="outline" size="sm" disabled={seeding} onClick={addGettingStarted}
              title="Add ready-made guides that explain the document editor">
              {seeding ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <BookOpen className="mr-1.5 h-4 w-4" />} Getting started
            </Button>
          )}
          {/* Uploading a file adds reference material — that's the Knowledge base, not a spec — so the
              product Specs tab omits Upload (it lives on the Knowledge tab). */}
          {!isProduct && (
            <Button variant="outline" size="sm" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
              {uploading ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Upload className="mr-1.5 h-4 w-4" />} Upload
            </Button>
          )}
          {canManage && (
            <Button variant="outline" size="sm" disabled={creatingFolder || (isProduct && !product!.rootFolderId)} onClick={createRootFolder}
              title={isProduct ? 'Create a folder inside this product' : "Create a top-level folder in this workspace's library"}>
              {creatingFolder ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <FolderPlus className="mr-1.5 h-4 w-4" />} New folder
            </Button>
          )}
          <Button size="sm" onClick={() => setNewDocOpen(true)}>
            <Plus className="mr-1.5 h-4 w-4" /> {isProduct ? 'New spec' : 'New document'}
          </Button>
        </div>
      </div>

      {view === 'tree' ? (
        <div className="flex min-h-0 flex-1">
          <aside className="w-[280px] shrink-0 overflow-y-auto border-r border-border bg-card p-3">
            <WorkspaceDocsSidebar
              slug={slug}
              activeDocId={selectedId}
              onSelectDoc={selectDoc}
              onSelectRoot={() => setSelectedId(null)}
              canManage={canManage}
              canShare={isManager && !isProduct}
              product={product}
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
        <DocumentsListing slug={slug} view={view} onOpen={openDoc} onMeta={setMeta} product={product} />
      )}
      <NewDocumentDialog
        slug={slug}
        open={newDocOpen}
        onOpenChange={setNewDocOpen}
        contextName={isProduct ? product!.productName : (wsList.find((w) => w.slug === slug)?.name || slug)}
        productId={isProduct ? product!.productId : undefined}
        folderId={isProduct ? product!.rootFolderId : undefined}
        onCreated={onDocCreated}
      />
      {dialogNode}
    </div>
  );
}
