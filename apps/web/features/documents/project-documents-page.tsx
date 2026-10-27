'use client';

/**
 * Documents (/documents/{owner}/{repo}) — a project's specs, diagrams and files as an editor:
 *   left   — <FileExplorer>: project name (switch project), New / Refresh / Search (a dialog) /
 *            Filter under it,
 *            the folder tree with every spec, diagram, data model, mockup, drawing and file;
 *   right  — <EditorTabs>: each item opens in its own tab (specs and diagrams in their editor,
 *            files in a preview); + adds an empty tab showing the welcome screen, and the next
 *            item opened from it takes its place; tabs stay open per project.
 * Same project APIs as the Specs page. This is where opening a project lands, and /documents
 * reopens the last project used here with its tabs — so it looks the same however you arrive.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  Check, ChevronDown, File, FileCode, FilePlus, FileText, Filter, Folder, FolderPlus, Image as ImageIcon,
  Loader2, Plus, RefreshCw, Search, Sparkles, Upload,
} from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { ROUTES } from '@/lib/routes';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { KindIcon } from '@/components/artifacts/kind-icon';
import { FileExplorer, ExplorerIconButton, type ExplorerNode } from '@/components/explorer/file-explorer';
import { EditorTabs, editorTabDomId } from '@/components/explorer/editor-tabs';
import { FilePreview } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { DocWorkspace } from '@/app/(app)/[owner]/[repo]/docs/[docId]/doc-workspace';
import { uploadFileToFolder } from '@/features/specs/specs-page';
import { AssistantPane } from '@/components/workspace/assistant-pane';
import { NewFileDialog, type NewFileKind } from './new-file-dialog';
import { DocumentsWelcome } from './documents-welcome';
import { SearchDialog, type SearchEntry } from './search-dialog';
import { RenameInput } from '@/components/explorer/rename-input';

import { DOCUMENTS_LAST_PROJECT_KEY, documentsTabsKey as tabsKey } from './keys';

interface ApiDoc { id: string; title: string; folder_id: string | null; artifact_kind?: string | null }
interface ApiFolder { id: string; name: string; parent_id: string | null }
interface ApiFile { id: string; name: string; folder_id?: string | null; mime_type?: string | null }
interface Repo { name: string; visibility?: string; owner?: { username: string } | null }

type ItemKind = 'spec' | 'visual' | 'file';
interface Item { id: string; name: string; kind: ItemKind; folderId: string | null; artifactKind?: string | null; mimeType?: string }
// 'new' = an empty tab (the welcome screen); its id is 'new:…'.
interface TabRef { id: string; kind: 'doc' | 'file' | 'new' }

const KIND_LABELS: Record<ItemKind, string> = { spec: 'Specs', visual: 'Diagrams & models', file: 'Files' };
const IMG = ['png', 'jpg', 'jpeg', 'gif', 'svg', 'webp', 'bmp', 'ico', 'avif'];
const byName = (a: { name: string }, b: { name: string }) =>
  a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true });

/** The item's type icon — coloured by type, or grey with `muted` (the path bar); `small` = 14px. */
function itemIcon(item: Item, muted = false, small = false) {
  const tone = (color: string) => cn(small ? 'h-3.5 w-3.5' : 'h-4 w-4', 'shrink-0', muted ? 'text-muted-foreground' : color);
  if (item.kind !== 'file') return <KindIcon kind={item.artifactKind} className={tone('text-primary')} />;
  const ext = (item.name.split('.').pop() || '').toLowerCase();
  const mt = (item.mimeType || '').toLowerCase();
  if (mt.startsWith('image/') || IMG.includes(mt) || IMG.includes(ext)) return <ImageIcon className={tone('text-purple-500')} />;
  if (mt.includes('pdf') || ext === 'pdf') return <FileCode className={tone('text-red-500')} />;
  return <File className={tone('text-muted-foreground')} />;
}

export function ProjectDocumentsPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();
  const searchParams = useSearchParams();
  const qc = useQueryClient();

  // ── Data (same queries / cache entries as the Specs page) ──────────────────────────────────
  const docsQ = useApiQuery<{ documents: ApiDoc[] }>(queryKeys.docs.list(owner, repo), `/repos/${owner}/${repo}/documents`);
  const foldersQ = useApiQuery<ApiFolder[]>(queryKeys.folders.list(owner, repo), `/repos/${owner}/${repo}/folders`);
  const filesQ = useApiQuery<ApiFile[]>(queryKeys.folders.files(owner, repo), `/repos/${owner}/${repo}/folders/files`);
  const reposQ = useApiQuery<{ repositories: Repo[] }>(['repos'], '/repos', { staleTime: 60_000 });
  const loading = docsQ.isLoading || foldersQ.isLoading || filesQ.isLoading;
  // The search box's shortcut label (⌘K on Apple devices, Ctrl K elsewhere); set after mount (SSR-safe).
  const [modKey, setModKey] = useState('Ctrl K');
  useEffect(() => {
    if (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent)) setModKey('⌘K');
  }, []);
  const refreshing = docsQ.isFetching || foldersQ.isFetching || filesQ.isFetching;

  const items = useMemo<Item[]>(() => [
    ...(docsQ.data?.documents ?? []).map((d) => ({
      id: d.id, name: d.title || 'Untitled', folderId: d.folder_id ?? null, artifactKind: d.artifact_kind,
      kind: (!d.artifact_kind || d.artifact_kind === 'markdown' ? 'spec' : 'visual') as ItemKind,
    })),
    ...(Array.isArray(filesQ.data) ? filesQ.data : []).map((f) => ({
      id: f.id, name: f.name, folderId: f.folder_id ?? null, kind: 'file' as ItemKind, mimeType: f.mime_type || '',
    })),
  ], [docsQ.data, filesQ.data]);
  const itemById = useMemo(() => new Map(items.map((i) => [i.id, i])), [items]);
  const folders = useMemo(() => (Array.isArray(foldersQ.data) ? foldersQ.data : []), [foldersQ.data]);

  // ── Explorer: search (dialog), filter, expanded folders ────────────────────────────────────
  const [searchOpen, setSearchOpen] = useState(false);
  // ⌘K / Ctrl+K opens the file search from anywhere on the page (a modifier shortcut, so it can't
  // fire while typing — WCAG 2.1.4).
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setSearchOpen(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
  const [kinds, setKinds] = useState<Set<ItemKind>>(new Set(['spec', 'visual', 'file']));
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const filtering = kinds.size < 3;

  const tree = useMemo<ExplorerNode[]>(() => {
    const folderIds = new Set(folders.map((f) => f.id));
    const childFolders = new Map<string | null, ApiFolder[]>();
    folders.forEach((f) => {
      const parent = f.parent_id && folderIds.has(f.parent_id) ? f.parent_id : null;
      childFolders.set(parent, [...(childFolders.get(parent) ?? []), f]);
    });
    const visible = items.filter((i) => kinds.has(i.kind));
    const itemsIn = new Map<string | null, Item[]>();
    visible.forEach((i) => {
      const at = i.folderId && folderIds.has(i.folderId) ? i.folderId : null;
      itemsIn.set(at, [...(itemsIn.get(at) ?? []), i]);
    });
    const build = (parent: string | null): ExplorerNode[] => {
      const subfolders = (childFolders.get(parent) ?? []).slice().sort(byName).flatMap((f) => {
        const children = build(f.id);
        // While filtering, hide folders with nothing matching inside.
        if (filtering && children.length === 0) return [];
        return [{ id: f.id, name: f.name, type: 'folder' as const, children }];
      });
      const leaves = (itemsIn.get(parent) ?? []).slice().sort(byName).map((i) => ({
        id: i.id, name: i.name, type: 'item' as const, icon: itemIcon(i, false, true),
      }));
      return [...subfolders, ...leaves];
    };
    return build(null);
  }, [folders, items, kinds, filtering]);

  // While filtering, every folder that's left is shown open.
  const shownExpanded = useMemo(() => {
    if (!filtering) return expanded;
    const all = new Set<string>();
    const walk = (nodes: ExplorerNode[]) => nodes.forEach((n) => { if (n.type === 'folder') { all.add(n.id); walk(n.children ?? []); } });
    walk(tree);
    return all;
  }, [filtering, expanded, tree]);
  const toggleFolder = (id: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      next.has(id) ? next.delete(id) : next.add(id);
      return next;
    });

  // ── Tabs + open folders: remembered per project; the active tab mirrored in ?doc= ──────────
  const projectKey = `${owner}/${repo}`;
  const [tabs, setTabs] = useState<TabRef[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  // Which project `tabs` belong to — nothing is saved until this project's tabs are restored.
  const [tabsFor, setTabsFor] = useState<string | null>(null);
  useEffect(() => {
    try { window.localStorage.setItem(DOCUMENTS_LAST_PROJECT_KEY, projectKey); } catch { /* ignore */ }
    let saved: { open?: TabRef[]; active?: string | null; expanded?: string[] } = {};
    try { saved = JSON.parse(window.localStorage.getItem(tabsKey(owner, repo)) || '{}'); } catch { /* ignore */ }
    let open = Array.isArray(saved.open) ? saved.open : [];
    let active = saved.active ?? open[open.length - 1]?.id ?? null;
    const fromUrl = searchParams?.get('doc');
    if (fromUrl) {
      if (!open.some((t) => t.id === fromUrl)) open = [...open, { id: fromUrl, kind: 'doc' }];
      active = fromUrl;
    }
    setTabs(open);
    setActiveId(active);
    setExpanded(new Set(Array.isArray(saved.expanded) ? saved.expanded : []));
    setTabsFor(projectKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [projectKey]);

  // Once the lists load: drop tabs whose item is gone, and fix a ?doc= that is really a file.
  useEffect(() => {
    // Wait for fresh lists — a just-created item isn't in a list that is still refetching.
    if (loading || refreshing || tabsFor !== projectKey) return;
    setTabs((prev) => {
      const next = prev
        .filter((t) => t.kind === 'new' || itemById.has(t.id))
        .map((t): TabRef => (t.kind === 'new' ? t : { id: t.id, kind: itemById.get(t.id)!.kind === 'file' ? 'file' : 'doc' }));
      return next.length === prev.length && next.every((t, i) => t.kind === prev[i].kind) ? prev : next;
    });
  }, [loading, refreshing, itemById, tabsFor, projectKey]);
  useEffect(() => {
    if (activeId && !tabs.some((t) => t.id === activeId)) setActiveId(tabs[tabs.length - 1]?.id ?? null);
  }, [tabs, activeId]);

  // Persist + mirror the active item in the address.
  useEffect(() => {
    if (tabsFor !== projectKey) return;
    try {
      window.localStorage.setItem(tabsKey(owner, repo), JSON.stringify({ open: tabs, active: activeId, expanded: [...expanded] }));
    } catch { /* ignore */ }
    try {
      const url = new URL(window.location.href);
      const activeItem = tabs.find((t) => t.id === activeId && t.kind !== 'new');
      if (activeItem) url.searchParams.set('doc', activeItem.id); else url.searchParams.delete('doc');
      if (url.search !== window.location.search) window.history.replaceState(null, '', url.pathname + url.search);
    } catch { /* ignore */ }
  }, [tabs, activeId, expanded, tabsFor, projectKey, owner, repo]);

  // Show a tab for an item: switch to it if it's open, else open it — in place of the active tab
  // when that one is an empty (new) tab, otherwise at the end.
  const placeTab = (ref: TabRef) => {
    setTabs((prev) => {
      if (prev.some((t) => t.id === ref.id)) return prev;
      const at = prev.findIndex((t) => t.id === activeId && t.kind === 'new');
      if (at < 0) return [...prev, ref];
      const next = prev.slice();
      next[at] = ref;
      return next;
    });
    setActiveId(ref.id);
  };
  const openItem = (id: string) => {
    const item = itemById.get(id);
    if (!item) return;
    placeTab({ id, kind: item.kind === 'file' ? 'file' : 'doc' });
  };
  // Rename a spec / visual item (its title), a file or a folder — same APIs as the Specs page.
  const renameItem = async (id: string, isFolder: boolean, name: string) => {
    try {
      if (isFolder) {
        await apiFetch(`/repos/${owner}/${repo}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) });
        await qc.invalidateQueries({ queryKey: queryKeys.folders.list(owner, repo) });
        return;
      }
      const item = itemById.get(id);
      if (!item) return;
      if (item.kind === 'file') {
        await apiFetch(`/repos/${owner}/${repo}/folders/files/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) });
        await qc.invalidateQueries({ queryKey: queryKeys.folders.files(owner, repo) });
      } else {
        await apiFetch(`/repos/${owner}/${repo}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title: name }) });
        await Promise.all([
          qc.invalidateQueries({ queryKey: queryKeys.docs.list(owner, repo) }),
          qc.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, id) }),
        ]);
      }
    } catch (err: any) {
      toast.error(err?.message || 'Could not rename. Please try again.');
      throw err;
    }
  };
  // Delete (from the explorer row menu or the Delete key), after a confirm dialog.
  const [toDelete, setToDelete] = useState<{ id: string; name: string; isFolder: boolean } | null>(null);
  const [deleting, setDeleting] = useState(false);
  const confirmDelete = async () => {
    if (!toDelete || deleting) return;
    const { id, isFolder } = toDelete;
    setDeleting(true);
    try {
      if (isFolder) {
        await apiFetch(`/repos/${owner}/${repo}/folders/${id}`, { method: 'DELETE' });
      } else if (itemById.get(id)?.kind === 'file') {
        await apiFetch(`/repos/${owner}/${repo}/folders/files/${id}`, { method: 'DELETE' });
      } else {
        await apiFetch(`/repos/${owner}/${repo}/documents/${id}`, { method: 'DELETE' });
      }
      // Close the tabs of what was deleted (for a folder: everything inside it, at any depth).
      let gone = new Set([id]);
      if (isFolder) {
        const inside = new Set([id]);
        let grew = true;
        while (grew) {
          grew = false;
          for (const f of folders) if (f.parent_id && inside.has(f.parent_id) && !inside.has(f.id)) { inside.add(f.id); grew = true; }
        }
        gone = new Set(items.filter((i) => i.folderId && inside.has(i.folderId)).map((i) => i.id));
      }
      const remaining = tabs.filter((t) => !gone.has(t.id));
      if (remaining.length !== tabs.length) {
        setTabs(remaining);
        if (activeId && gone.has(activeId)) setActiveId(remaining[remaining.length - 1]?.id ?? null);
      }
      try { gone.forEach((g) => localStorage.removeItem(`doc_${g}_draft`)); } catch { /* ignore */ }
      await Promise.all([
        qc.invalidateQueries({ queryKey: queryKeys.docs.list(owner, repo) }),
        qc.invalidateQueries({ queryKey: queryKeys.folders.list(owner, repo) }),
        qc.invalidateQueries({ queryKey: queryKeys.folders.files(owner, repo) }),
      ]);
      toast.success(isFolder ? 'Folder deleted' : 'Deleted');
      setToDelete(null);
    } catch (err: any) {
      toast.error(err?.message || 'Could not delete. Please try again.');
    } finally {
      setDeleting(false);
    }
  };

  // The path bar's name, being renamed in place.
  const [pathRenaming, setPathRenaming] = useState<string | null>(null);

  // + in the tab strip: a new empty tab (the welcome screen).
  const newTab = () => {
    const id = `new:${Date.now().toString(36)}`;
    setTabs((prev) => [...prev, { id, kind: 'new' }]);
    setActiveId(id);
  };
  const closeTab = (id: string) => {
    const i = tabs.findIndex((t) => t.id === id);
    const next = tabs.filter((t) => t.id !== id);
    setTabs(next);
    // Closing the active tab activates its neighbour (the next one, else the previous).
    if (id === activeId) setActiveId(next[Math.min(i, next.length - 1)]?.id ?? null);
  };

  // ── Actions: new spec / folder, upload, refresh ────────────────────────────────────────────
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [folderDialog, setFolderDialog] = useState(false);
  const [folderName, setFolderName] = useState('');
  const [creatingFolder, setCreatingFolder] = useState(false);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: queryKeys.docs.list(owner, repo) });
    qc.invalidateQueries({ queryKey: queryKeys.folders.list(owner, repo) });
    qc.invalidateQueries({ queryKey: queryKeys.folders.files(owner, repo) });
  };
  const upload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const selected = e.target.files;
    if (!selected?.length) return;
    setUploading(true);
    try {
      for (const f of Array.from(selected)) await uploadFileToFolder(owner, repo, f, null);
      await qc.invalidateQueries({ queryKey: queryKeys.folders.files(owner, repo) });
    } catch (err: any) {
      toast.error(err?.message || 'Failed to upload file(s). Please try again.');
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };
  const createFolder = async () => {
    const name = folderName.trim();
    if (!name || creatingFolder) return;
    setCreatingFolder(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/folders`, { method: 'POST', body: JSON.stringify({ name }) });
      setFolderDialog(false);
      setFolderName('');
      await qc.invalidateQueries({ queryKey: queryKeys.folders.list(owner, repo) });
    } catch (err: any) {
      toast.error(err?.message || 'Failed to create folder. Please try again.');
    } finally {
      setCreatingFolder(false);
    }
  };

  // New File dialog (from the + menu and the welcome screen); a created item opens in a tab.
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [newFileKind, setNewFileKind] = useState<NewFileKind>('markdown');
  const openNewFile = (kind: NewFileKind = 'markdown') => { setNewFileKind(kind); setNewFileOpen(true); };
  const folderOptions = useMemo(() => {
    const byId = new Map(folders.map((f) => [f.id, f]));
    const pathOf = (f: ApiFolder, depth = 0): string => {
      const parent = f.parent_id ? byId.get(f.parent_id) : undefined;
      return parent && depth < 20 ? `${pathOf(parent, depth + 1)} / ${f.name}` : f.name;
    };
    return folders.map((f) => ({ id: f.id, path: pathOf(f) })).sort((a, b) => a.path.localeCompare(b.path));
  }, [folders]);
  const onCreated = async (id: string) => {
    await qc.invalidateQueries({ queryKey: queryKeys.docs.list(owner, repo) });
    placeTab({ id, kind: 'doc' });
  };

  // Project assistant on the right (from "Ask the agent" / the ✦ button); chips prefill it.
  const [agentOpen, setAgentOpen] = useState(false);
  const [agentSeed, setAgentSeed] = useState<{ text: string; n: number } | undefined>(undefined);
  const askAgent = (prompt?: string) => {
    setAgentOpen(true);
    if (prompt) setAgentSeed((prev) => ({ text: prompt, n: (prev?.n ?? 0) + 1 }));
  };

  // ── Render ─────────────────────────────────────────────────────────────────────────────────
  const repos = (reposQ.data?.repositories ?? []).filter((r) => r.owner?.username);
  const currentRepo = repos.find((r) => r.owner?.username === owner && r.name === repo);
  const specCount = items.filter((i) => i.kind !== 'file').length;
  const projectTitle = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="-mx-1 flex min-w-0 max-w-full items-center gap-1 rounded px-1 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
          aria-label={`Project: ${repo}. Switch project`}
        >
          <span className="truncate">{repo}</span>
          <ChevronDown aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-64" onCloseAutoFocus={(e) => e.preventDefault()}>
        <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Projects</DropdownMenuLabel>
        {repos.length === 0 && <div className="px-2 py-1.5 text-sm text-muted-foreground">No other projects</div>}
        {repos.map((r) => {
          const current = r.owner!.username === owner && r.name === repo;
          return (
            <DropdownMenuItem
              key={`${r.owner!.username}/${r.name}`}
              onClick={() => { if (!current) router.push(ROUTES.documentsProject(r.owner!.username, r.name)); }}
              className="justify-between gap-2"
            >
              <span className="truncate">{r.owner!.username}/{r.name}</span>
              {current && <Check className="h-4 w-4 shrink-0" />}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const explorerActions = (
    <>
      <DropdownMenu modal={false}>
        <IconTooltip label="New">
          <DropdownMenuTrigger asChild>
            <Button variant="ghost" size="sm" className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground" aria-label="New">
              {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            </Button>
          </DropdownMenuTrigger>
        </IconTooltip>
        <DropdownMenuContent align="end" className="w-48" onCloseAutoFocus={(e) => e.preventDefault()}>
          <DropdownMenuItem onClick={() => openNewFile()}>
            <FilePlus className="mr-2 h-4 w-4" /> New file
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => { setFolderName(''); setFolderDialog(true); }}>
            <FolderPlus className="mr-2 h-4 w-4" /> New folder
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem onClick={() => fileInputRef.current?.click()} disabled={uploading}>
            <Upload className="mr-2 h-4 w-4" /> Upload file
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ExplorerIconButton label="Refresh" onClick={refresh}>
        <RefreshCw className={cn('h-3.5 w-3.5', refreshing && 'animate-spin')} />
      </ExplorerIconButton>
      <DropdownMenu>
        <IconTooltip label="Filter">
          <DropdownMenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className={cn('h-7 w-7 p-0 text-muted-foreground hover:text-foreground', kinds.size < 3 && 'text-primary')}
              aria-label="Filter"
            >
              <Filter className="h-3.5 w-3.5" />
            </Button>
          </DropdownMenuTrigger>
        </IconTooltip>
        <DropdownMenuContent align="end" className="w-52" onCloseAutoFocus={(e) => e.preventDefault()}>
          <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Show</DropdownMenuLabel>
          {(Object.keys(KIND_LABELS) as ItemKind[]).map((k) => (
            <DropdownMenuItem
              key={k}
              className="justify-between gap-2"
              onSelect={(e) => {
                e.preventDefault();
                setKinds((prev) => {
                  const next = new Set(prev);
                  if (next.has(k)) { if (next.size > 1) next.delete(k); } else next.add(k);
                  return next;
                });
              }}
            >
              {KIND_LABELS[k]}
              {kinds.has(k) && <Check className="h-4 w-4 shrink-0" />}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );

  // Search dialog entries: every item in the project (whatever the explorer filter shows), by name.
  const searchEntries = useMemo<SearchEntry[]>(() => {
    const pathById = new Map(folderOptions.map((f) => [f.id, f.path]));
    return items.slice().sort(byName).map((i) => ({
      id: i.id, name: i.name, icon: itemIcon(i), path: i.folderId ? pathById.get(i.folderId) : undefined,
    }));
  }, [items, folderOptions]);
  // Opening from search also expands the item's folders so it shows (selected) in the explorer.
  const openFromSearch = (id: string) => {
    const item = itemById.get(id);
    if (item?.folderId) {
      const parentOf = new Map(folders.map((f) => [f.id, f.parent_id]));
      setExpanded((prev) => {
        const next = new Set(prev);
        let at: string | null | undefined = item.folderId;
        for (let n = 0; at && n < 50; n++) { next.add(at); at = parentOf.get(at); }
        return next;
      });
    }
    openItem(id);
  };

  // The folders an item sits in, outermost first ("docs", "guides").
  const folderChain = (folderId: string | null): string[] => {
    const byId = new Map(folders.map((f) => [f.id, f]));
    const chain: string[] = [];
    let at = folderId ? byId.get(folderId) : undefined;
    for (let n = 0; at && n < 50; n++) {
      chain.unshift(at.name);
      at = at.parent_id ? byId.get(at.parent_id) : undefined;
    }
    return chain;
  };
  // Header under the tabs: the item's path (📁 docs / guides / 📄 Getting Started),
  // small, all in the same style. An item outside any folder shows just its name.
  const titleRow = (item: Item) => {
    const chain = folderChain(item.folderId);
    const fullPath = [...chain, item.name].join(' / ');
    return (
      <div className="flex h-9 items-center px-4">
        <nav aria-label="Path" className="flex min-w-0 flex-1 items-center gap-1.5 text-[12.5px]" title={fullPath}>
          {chain.length > 0 && (
            <>
              <Folder aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <span className="min-w-0 truncate text-muted-foreground">{chain.join(' / ')}</span>
              <span aria-hidden className="shrink-0 text-muted-foreground">/</span>
            </>
          )}
          <span className="flex min-w-0 shrink-0 items-center gap-1.5" style={{ maxWidth: chain.length ? '70%' : '100%' }}>
            {itemIcon(item, true, true)}
            {pathRenaming === item.id ? (
              <RenameInput
                value={item.name}
                onSubmit={async (name) => { await renameItem(item.id, false, name); setPathRenaming(null); }}
                onCancel={() => setPathRenaming(null)}
                className="w-64 flex-none"
              />
            ) : (
              // Click the name to rename it.
              <button
                type="button"
                onClick={() => setPathRenaming(item.id)}
                className="truncate rounded px-1 py-0.5 text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                aria-label={`${item.name} (rename)`}
                title="Rename"
              >
                {item.name}
              </button>
            )}
          </span>
        </nav>
      </div>
    );
  };

  const active = activeId ? itemById.get(activeId) : undefined;
  const activeTab = tabs.find((t) => t.id === activeId);

  return (
    <div className="flex h-[calc(100vh-3rem)] gap-2.5 overflow-hidden bg-canvas p-2.5">
      <input ref={fileInputRef} type="file" multiple className="hidden" onChange={upload} />
      <h1 className="sr-only">Documents — {repo}</h1>

      <aside aria-label="Explorer" className="w-64 shrink-0 overflow-hidden rounded-[14px] border bg-card shadow-sm">
        <FileExplorer
          title={projectTitle}
          subtitle={[owner, currentRepo?.visibility && (currentRepo.visibility === 'public' ? 'Public' : 'Private'), !loading && `${specCount} ${specCount === 1 ? 'spec' : 'specs'}`].filter(Boolean).join(' · ')}
          actions={explorerActions}
          toolbar={
            <button
              type="button"
              onClick={() => setSearchOpen(true)}
              aria-keyshortcuts="Control+K Meta+K"
              className="flex h-8 w-full items-center gap-2 rounded-lg border border-foreground/45 bg-card px-2.5 text-xs text-muted-foreground outline-none transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring dark:border-foreground/40"
            >
              <Search aria-hidden className="h-3.5 w-3.5 shrink-0" />
              <span className="flex-1 text-left">Find a file</span>
              <kbd className="rounded border border-b-2 px-1 font-sans text-[10.5px]">{modKey}</kbd>
            </button>
          }
          nodes={tree}
          expanded={shownExpanded}
          onToggle={toggleFolder}
          activeId={activeId}
          onOpen={(n) => openItem(n.id)}
          onRename={(n, name) => renameItem(n.id, n.type === 'folder', name)}
          onDelete={(n) => setToDelete({ id: n.id, name: n.name, isFolder: n.type === 'folder' })}
          loading={loading}
          emptyText={filtering ? 'Nothing matches.' : 'No specs or files yet.'}
        />
      </aside>

      <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-[14px] border bg-card shadow-sm">
        {tabs.length > 0 && (
          <EditorTabs
            tabs={tabs.flatMap((t) => {
              if (t.kind === 'new') return [{ id: t.id, title: 'New tab', icon: <FilePlus className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> }];
              const item = itemById.get(t.id);
              return item ? [{ id: t.id, title: item.name, icon: itemIcon(item, false, true) }] : [];
            })}
            activeId={activeId}
            onSelect={setActiveId}
            onClose={closeTab}
            onNew={newTab}
            panelId="documents-editor-panel"
            actions={
              <Button
                variant="outline"
                size="sm"
                className={cn('h-[30px] gap-1.5 rounded-lg bg-card px-2.5 text-xs font-semibold', agentOpen && 'border-primary text-accent-foreground bg-accent')}
                onClick={() => setAgentOpen((v) => !v)}
                aria-pressed={agentOpen}
              >
                <Sparkles aria-hidden className="h-3.5 w-3.5" />
                {agentOpen ? 'Hide agent' : 'Ask agent'}
              </Button>
            }
          />
        )}
        <div
          id="documents-editor-panel"
          role={activeId ? 'tabpanel' : undefined}
          aria-labelledby={activeId ? editorTabDomId(activeId) : undefined}
          className="flex min-h-0 flex-1 overflow-hidden"
        >
          {active && activeTab?.kind === 'doc' ? (
            <DocWorkspace
              key={active.id}
              owner={owner}
              repo={repo}
              docId={active.id}
              inlineHeader
              compactHeader
              panelDialogs
              compactMeta
              hideTitle
              // Spec details, readiness and panels are hidden here for now — remove to show them.
              hideDetails
              // Specs (.md) are edited in place here.
              directEdit
              agentRail={false}
              header={titleRow(active)}
            />
          ) : active && activeTab?.kind === 'file' ? (
            <FilePreview
              key={active.id}
              file={{ id: active.id, name: active.name, mimeType: active.mimeType || '' }}
              owner={owner}
              repo={repo}
              header={titleRow(active)}
            />
          ) : (
            /* Nothing open, or an empty (new) tab: the welcome screen (new file / ask the agent) */
            <div className="relative flex min-w-0 flex-1">
              <DocumentsWelcome onNewFile={openNewFile} onAskAgent={askAgent} />
            </div>
          )}
        </div>
      </section>

      {agentOpen && (
        <aside aria-label="Assistant" className="flex w-[380px] shrink-0 flex-col overflow-hidden rounded-[14px] border bg-card shadow-sm">
          <AssistantPane
            owner={owner}
            repo={repo}
            pathname={ROUTES.project.specs(owner, repo)}
            onClose={() => setAgentOpen(false)}
            seed={agentSeed}
          />
        </aside>
      )}

      <Dialog open={!!toDelete} onOpenChange={(o) => { if (!o && !deleting) setToDelete(null); }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Delete “{toDelete?.name}”?</DialogTitle>
            <DialogDescription>
              {toDelete?.isFolder
                ? 'This deletes the folder and everything in it. This cannot be undone.'
                : 'This cannot be undone.'}
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setToDelete(null)} disabled={deleting}>Cancel</Button>
            <Button variant="destructive" onClick={confirmDelete} disabled={deleting}>
              {deleting && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <SearchDialog open={searchOpen} onOpenChange={setSearchOpen} entries={searchEntries} onSelect={openFromSearch} />

      <NewFileDialog
        open={newFileOpen}
        onOpenChange={setNewFileOpen}
        owner={owner}
        repo={repo}
        folders={folderOptions}
        initialKind={newFileKind}
        onCreated={onCreated}
      />

      <Dialog open={folderDialog} onOpenChange={setFolderDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New folder</DialogTitle>
            <DialogDescription>Create a new top-level folder in {repo}.</DialogDescription>
          </DialogHeader>
          <Input
            placeholder="Folder name"
            value={folderName}
            onChange={(e) => setFolderName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') createFolder(); }}
            autoFocus
          />
          <DialogFooter>
            <Button variant="outline" onClick={() => setFolderDialog(false)}>Cancel</Button>
            <Button disabled={!folderName.trim() || creatingFolder} onClick={createFolder}>
              {creatingFolder ? 'Creating…' : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
