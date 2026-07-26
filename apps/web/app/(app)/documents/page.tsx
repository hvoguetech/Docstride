'use client';

/**
 * Documents — the workspace knowledge hub (atlas #421/#437). Documents & folders are
 * WORKSPACE-level, independent of projects; access is grant-based (owner/admin see all, others
 * see only what they're granted — via a workspace doc-space grant, a per-doc/folder share, or
 * authorship). Authoring lives in the BUILDER: "New" opens the Builder's spec-first create flow
 * (/builder?new=workspace) and opening a doc opens the Builder's workspace doc view. This hub is
 * for browsing, organizing (folders), and — for owners/admins — managing workspace-wide access.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
} from '@/components/ui/dropdown-menu';
import { ManageAccessDialog } from './manage-access-dialog';
import {
  FileText, Folder as FolderIcon, FolderPlus, Plus, Search, Loader2, MoreVertical,
  ChevronRight, ChevronDown, Sparkles,
} from 'lucide-react';

type Doc = { id: string; title: string; folder_id: string | null; workspace_id: string | null; updated_at?: string | null };
type Folder = { id: string; name: string; parent_id: string | null; path?: string | null };
type Workspace = { id: string; slug: string; name?: string };

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
type FolderDialogState = { mode: 'new' | 'rename'; parentId: string | null; folderId?: string; initial?: string } | null;

export default function DocumentsHubPage() {
  const router = useRouter();
  const [slug, setSlug] = useState<string | null>(null);
  const [wsList, setWsList] = useState<Workspace[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const [folders, setFolders] = useState<Folder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [isManager, setIsManager] = useState(false);

  const [folderDialog, setFolderDialog] = useState<FolderDialogState>(null);
  const [folderName, setFolderName] = useState('');
  const [dialogBusy, setDialogBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

  // Resolve the active workspace: the remembered slug (Settings key), else the first.
  useEffect(() => {
    (async () => {
      try {
        const r = await apiFetch<{ workspaces: Workspace[] }>('/workspaces');
        const list = r?.workspaces ?? [];
        setWsList(list);
        const saved = typeof window !== 'undefined' ? localStorage.getItem(ACTIVE_WS_KEY) : null;
        const chosen = list.find((w) => w.slug === saved) ?? list[0];
        setSlug(chosen?.slug ?? null);
        if (!chosen) setLoading(false);
      } catch (e: any) {
        setError(e?.message || 'Failed to load workspaces');
        setLoading(false);
      }
    })();
  }, []);

  const load = useCallback(async (s: string) => {
    setLoading(true);
    setError(null);
    try {
      const [d, f] = await Promise.all([
        apiFetch<{ documents: Doc[] }>(`/workspaces/${s}/documents`),
        apiFetch<Folder[]>(`/workspaces/${s}/folders`),
      ]);
      setDocs(d?.documents ?? []);
      setFolders(f ?? []);
    } catch (e: any) {
      setError(e?.message || 'Failed to load documents');
      setDocs([]); setFolders([]);
    } finally {
      setLoading(false);
    }
  }, []);

  // Manager probe: GET /doc-grants is owner/admin-only → success means we can manage access.
  const probeManager = useCallback(async (s: string) => {
    try { await apiFetch(`/workspaces/${s}/doc-grants`); setIsManager(true); }
    catch { setIsManager(false); }
  }, []);

  useEffect(() => { if (slug) { load(slug); probeManager(slug); } }, [slug, load, probeManager]);

  const switchWorkspace = (s: string) => {
    if (typeof window !== 'undefined') localStorage.setItem(ACTIVE_WS_KEY, s);
    setExpanded(new Set());
    setSlug(s);
  };

  const foldersByParent = useMemo(() => {
    const m = new Map<string | null, Folder[]>();
    for (const f of folders) {
      const k = f.parent_id ?? null;
      (m.get(k) ?? m.set(k, []).get(k)!).push(f);
    }
    for (const arr of m.values()) arr.sort((a, b) => a.name.localeCompare(b.name));
    return m;
  }, [folders]);

  const docsByFolder = useMemo(() => {
    const m = new Map<string | null, Doc[]>();
    for (const d of docs) {
      const k = d.folder_id ?? null;
      (m.get(k) ?? m.set(k, []).get(k)!).push(d);
    }
    for (const arr of m.values()) arr.sort((a, b) => a.title.localeCompare(b.title));
    return m;
  }, [docs]);

  const toggle = (id: string) =>
    setExpanded((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });

  const openDoc = (d: Doc) => { if (slug) router.push(`/workspaces/${slug}/docs/${d.id}`); };
  const newDoc = () => router.push('/builder?new=workspace');

  // ── Folder mutations ──
  const submitFolderDialog = async () => {
    if (!slug || !folderDialog) return;
    const name = folderName.trim();
    if (!name) return;
    setDialogBusy(true); setDialogError(null);
    try {
      if (folderDialog.mode === 'new') {
        await apiFetch(`/workspaces/${slug}/folders`, {
          method: 'POST',
          body: JSON.stringify({ name, parent_id: folderDialog.parentId }),
        });
      } else {
        await apiFetch(`/workspaces/${slug}/folders/${folderDialog.folderId}`, {
          method: 'PATCH', body: JSON.stringify({ name }),
        });
      }
      setFolderDialog(null); setFolderName('');
      await load(slug);
    } catch (e: any) {
      setDialogError(e?.message || 'Failed to save folder');
    } finally {
      setDialogBusy(false);
    }
  };

  const deleteFolder = async (f: Folder) => {
    if (!slug) return;
    if (!window.confirm(`Delete folder “${f.name}”? It must be empty.`)) return;
    try { await apiFetch(`/workspaces/${slug}/folders/${f.id}`, { method: 'DELETE' }); await load(slug); }
    catch (e: any) { setError(e?.message || 'Failed to delete folder'); }
  };

  const openNewFolder = (parentId: string | null) => { setFolderName(''); setDialogError(null); setFolderDialog({ mode: 'new', parentId }); };
  const openRenameFolder = (f: Folder) => { setFolderName(f.name); setDialogError(null); setFolderDialog({ mode: 'rename', parentId: f.parent_id, folderId: f.id, initial: f.name }); };

  const q = search.trim().toLowerCase();
  const searchMatches = q ? docs.filter((d) => d.title.toLowerCase().includes(q)) : [];

  // ── Tree rendering ──
  const renderFolder = (f: Folder, depth: number): React.ReactNode => {
    const isOpen = expanded.has(f.id);
    const childFolders = foldersByParent.get(f.id) ?? [];
    const childDocs = docsByFolder.get(f.id) ?? [];
    const count = childFolders.length + childDocs.length;
    return (
      <div key={f.id}>
        <div
          className="group flex items-center gap-1.5 rounded-md px-2 py-1.5 hover:bg-muted/60"
          style={{ paddingLeft: `${depth * 16 + 8}px` }}
        >
          <button type="button" onClick={() => toggle(f.id)} className="flex min-w-0 flex-1 items-center gap-1.5 text-left">
            {isOpen ? <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
            <FolderIcon className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="truncate text-sm font-medium">{f.name}</span>
            <span className="shrink-0 text-xs text-muted-foreground">{count > 0 ? count : ''}</span>
          </button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button type="button" className="shrink-0 rounded p-1 text-muted-foreground opacity-0 hover:bg-muted group-hover:opacity-100" title="Folder actions">
                <MoreVertical className="h-4 w-4" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onClick={() => openNewFolder(f.id)}><FolderPlus className="mr-2 h-4 w-4" /> New subfolder</DropdownMenuItem>
              <DropdownMenuItem onClick={() => openRenameFolder(f)}>Rename</DropdownMenuItem>
              <DropdownMenuItem onClick={() => deleteFolder(f)} className="text-red-600 focus:text-red-600">Delete</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        {isOpen && (
          <div>
            {childFolders.map((cf) => renderFolder(cf, depth + 1))}
            {childDocs.map((d) => renderDoc(d, depth + 1))}
            {count === 0 && (
              <div className="text-xs text-muted-foreground" style={{ paddingLeft: `${(depth + 1) * 16 + 26}px` }}>Empty</div>
            )}
          </div>
        )}
      </div>
    );
  };

  const renderDoc = (d: Doc, depth: number): React.ReactNode => (
    <button
      key={d.id}
      type="button"
      onClick={() => openDoc(d)}
      className="flex w-full items-center gap-1.5 rounded-md px-2 py-1.5 text-left hover:bg-muted/60"
      style={{ paddingLeft: `${depth * 16 + 26}px` }}
    >
      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
      <span className="truncate text-sm">{d.title}</span>
    </button>
  );

  const rootFolders = foldersByParent.get(null) ?? [];
  const rootDocs = docsByFolder.get(null) ?? [];
  const isEmpty = folders.length === 0 && docs.length === 0;

  return (
    <div className="container mx-auto max-w-4xl space-y-6 px-4 py-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Documents</h1>
          <p className="text-sm text-muted-foreground">Workspace knowledge — docs &amp; folders, independent of projects.</p>
        </div>
        <div className="flex items-center gap-2">
          {wsList.length > 1 && (
            <select
              value={slug ?? ''}
              onChange={(e) => switchWorkspace(e.target.value)}
              className="h-9 rounded-md border bg-background px-2 text-sm"
              aria-label="Active workspace"
            >
              {wsList.map((w) => <option key={w.id} value={w.slug}>{w.name || w.slug}</option>)}
            </select>
          )}
          {isManager && slug && <ManageAccessDialog slug={slug} />}
          <Button variant="outline" onClick={() => openNewFolder(null)} disabled={!slug}>
            <FolderPlus className="mr-1.5 h-4 w-4" /> Folder
          </Button>
          <Button onClick={newDoc} disabled={!slug}>
            <Plus className="mr-1.5 h-4 w-4" /> New
          </Button>
        </div>
      </div>

      <div className="relative max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input placeholder="Search documents…" className="pl-9" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>

      {loading && <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>}

      {error && !loading && (
        <div className="rounded-md border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">{error}</div>
      )}

      {!loading && !error && (
        q ? (
          <div className="rounded-xl border bg-card">
            {searchMatches.length > 0 ? searchMatches.map((d) => renderDoc(d, 0))
              : <p className="px-3 py-6 text-center text-sm text-muted-foreground">No documents match “{search}”.</p>}
          </div>
        ) : isEmpty ? (
          <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed py-16 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><FileText className="h-6 w-6" /></div>
            <h3 className="text-base font-semibold">No documents yet</h3>
            <p className="mt-1 max-w-xs text-sm text-muted-foreground">Create a document in the Builder, or add a folder to organize your workspace knowledge.</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              <Button onClick={newDoc}><Sparkles className="mr-1.5 h-4 w-4" /> New document</Button>
              <Button variant="outline" onClick={() => openNewFolder(null)}><FolderPlus className="mr-1.5 h-4 w-4" /> New folder</Button>
            </div>
          </div>
        ) : (
          <div className="rounded-xl border bg-card p-1">
            {rootFolders.map((f) => renderFolder(f, 0))}
            {rootDocs.map((d) => renderDoc(d, 0))}
          </div>
        )
      )}

      {/* New / rename folder dialog */}
      <Dialog open={!!folderDialog} onOpenChange={(o) => { if (!o) { setFolderDialog(null); setDialogError(null); } }}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{folderDialog?.mode === 'rename' ? 'Rename folder' : 'New folder'}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label htmlFor="folder-name">Folder name</Label>
              <Input
                id="folder-name"
                value={folderName}
                onChange={(e) => setFolderName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !dialogBusy) submitFolderDialog(); }}
                placeholder="e.g. Architecture"
                autoFocus
              />
            </div>
            {dialogError && <p className="text-sm text-destructive">{dialogError}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setFolderDialog(null)} disabled={dialogBusy}>Cancel</Button>
              <Button onClick={submitFolderDialog} disabled={dialogBusy || !folderName.trim()}>
                {dialogBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : (folderDialog?.mode === 'rename' ? 'Rename' : 'Create')}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
