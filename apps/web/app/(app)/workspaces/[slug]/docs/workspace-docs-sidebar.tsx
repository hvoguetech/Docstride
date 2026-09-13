'use client';

/**
 * Workspace docs explorer sidebar (atlas #437) — the repo `DocsSidebar` equivalent for the
 * workspace scope. Fetches the workspace's folders + documents, builds the folder tree (the
 * workspace API returns a FLAT folder list), and renders the shared `DocumentsTreeView` in
 * read-only nav mode with a workspace `linkBase`, so the Documents view is tree-left + spec-right
 * like the project Specs tab without the repo-only actions.
 *
 * Scope (atlas #654): with a `product`, the exact same tree is confined to that product's folder
 * subtree — folders filtered to `product_id`, the product's Documents folder mapped to the tree's
 * "Root", and every create/move/upload homed back on the product (mirrors the Knowledge tab's
 * scoping). Without it, the whole-workspace Documents view, unchanged.
 *
 * Everything the tree can DO in this scope is wired here, because the shared tree's built-in actions
 * target repo-only endpoints. That is the full folder/document/file CRUD surface — create a document
 * or upload a file into any folder (or the root), new subfolder, rename, move, merge, share,
 * knowledge graph, delete — plus a search box over docs/files. Prompts/confirms use the app's own
 * Dialog design system (never the browser's). `canManage` is workspace MEMBERSHIP (which is what the
 * folder/document endpoints actually gate on); sharing stays manager-only.
 */

import { useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { useApiQuery } from '@/lib/api-query';
import { DocumentsTreeView } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { WorkspaceShareDialog, type ShareTarget } from '@/app/(app)/documents/share-dialog';
import { RichKgDialog } from '@/components/governance/rich-kg-view';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { Input } from '@/components/ui/input';
import { FileText, File, Loader2, Search, X } from 'lucide-react';
import type { ProductDocsScope } from './docs-scope';

interface WsFolder { id: string; name: string; parent_id: string | null; path?: string | null; product_id?: string | null }
interface WsDoc { id: string; title: string; folder_id: string | null;
  product_id?: string | null;
  parse_status?: string | null; parse_error?: string | null }
interface WsFile { id: string; name: string; folderId: string | null; mimeType: string }
interface FolderNode {
  id: string; name: string; path: string; parentId: string | null;
  documentCount: number; children: FolderNode[];
}

function buildTree(flat: WsFolder[], docs: WsDoc[]): FolderNode[] {
  const byId = new Map<string, FolderNode>();
  flat.forEach((f) => byId.set(f.id, {
    id: f.id, name: f.name, path: f.path ?? '', parentId: f.parent_id ?? null,
    documentCount: 0, children: [],
  }));
  docs.forEach((d) => {
    const node = d.folder_id ? byId.get(d.folder_id) : null;
    if (node) node.documentCount += 1;
  });
  const roots: FolderNode[] = [];
  byId.forEach((node) => {
    const parent = node.parentId ? byId.get(node.parentId) : null;
    if (parent) parent.children.push(node); else roots.push(node);
  });
  return roots;
}
function findNode(nodes: FolderNode[], id: string): FolderNode | null {
  for (const n of nodes) { if (n.id === id) return n; const hit = findNode(n.children, id); if (hit) return hit; }
  return null;
}

export function WorkspaceDocsSidebar({
  slug, activeDocId, onSelectDoc, canManage = false, canShare = false, onSelectRoot, product,
}: {
  slug: string; activeDocId?: string | null; onSelectDoc?: (id: string) => void;
  // canManage = workspace member (folder/doc/file CRUD). canShare = owner/admin (grants).
  canManage?: boolean; canShare?: boolean;
  onSelectRoot?: () => void;
  product?: ProductDocsScope;   // present → confine the tree to this product (atlas #654)
}) {
  const qc = useQueryClient();
  const isProduct = !!product;
  const pid = product?.productId ?? null;
  const rootId = product?.rootFolderId ?? null;
  const { prompt, confirm, node: dialogNode } = useDialogs();
  const uploadInputRef = useRef<HTMLInputElement | null>(null);
  const uploadFolderRef = useRef<string | null>(null);
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);
  const [graphTarget, setGraphTarget] = useState<{ id: string; name: string } | null>(null);   // #670
  const [query, setQuery] = useState('');
  // Workspace mode pulls only workspace-level folders/docs (`?scope=workspace` excludes product-owned
  // ones); product mode pulls the full lists and filters to the product's subtree client-side (same
  // as the Knowledge tab, sharing its cache keys). Distinct keys keep the two caches separate.
  const docsUrl = isProduct ? `/workspaces/${slug}/documents` : `/workspaces/${slug}/documents?scope=workspace`;
  const foldersUrl = isProduct ? `/workspaces/${slug}/folders` : `/workspaces/${slug}/folders?scope=workspace`;
  const docsKey = isProduct ? ['ws-docs', slug] : ['ws-docs', slug, 'ws'];
  const foldersKey = isProduct ? ['ws-folders', slug] : ['ws-folders', slug, 'ws'];
  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: WsDoc[] }>(
    docsKey, docsUrl,
    // Poll while any upload is still parsing (#650) so the "Parsing…" badge clears itself, then stop.
    { refetchInterval: (q: any) =>
        (q?.state?.data?.documents?.some((d: WsDoc) => d.parse_status === 'parsing') ? 4000 : false) });
  const { data: folders, isLoading: lf } = useApiQuery<WsFolder[]>(foldersKey, foldersUrl);
  const { data: wsFiles } = useApiQuery<WsFile[]>(
    ['ws-files', slug], `/workspaces/${slug}/files`);

  // Folders in scope. Workspace mode = all returned. Product mode = the product's Documents folder
  // and everything UNDER it — descend by parent chain, not by folders.product_id (imports like
  // `.product/docs/**` set product_id only on the product root, so a product_id filter would drop
  // every real subfolder and leave the tree empty).
  const scopedFolders = useMemo(() => {
    const all = folders ?? [];
    if (!isProduct) return all;
    if (!rootId) return [];
    const kidsOf = new Map<string, WsFolder[]>();
    for (const f of all) { if (f.parent_id) { (kidsOf.get(f.parent_id) ?? kidsOf.set(f.parent_id, []).get(f.parent_id)!).push(f); } }
    const rootFolder = all.find((f) => f.id === rootId);
    const out: WsFolder[] = rootFolder ? [rootFolder] : [];
    const stack = [rootId];
    while (stack.length) { const cur = stack.pop()!; for (const c of kidsOf.get(cur) ?? []) { out.push(c); stack.push(c.id); } }
    return out;
  }, [folders, isProduct, rootId]);
  const fullTree = useMemo(() => buildTree(scopedFolders, docsResp?.documents ?? []), [scopedFolders, docsResp]);
  // Product mode maps the product's Documents folder to the tree's "Root", so its subfolders nest
  // under it and its own docs sit at the top (folder_id === rootId → null).
  const productRoot = useMemo(() => (isProduct && rootId ? findNode(fullTree, rootId) : null), [isProduct, rootId, fullTree]);
  const treeRoots = isProduct ? (productRoot?.children ?? []) : fullTree;
  const subtreeIds = useMemo(() => new Set(scopedFolders.map((f) => f.id)), [scopedFolders]);

  const documents = useMemo(() => {
    const all = docsResp?.documents ?? [];
    if (!isProduct) {
      return all.map((d) => ({
        id: d.id, title: d.title, folderId: d.folder_id ?? null,
        parseStatus: d.parse_status ?? null, parseError: d.parse_error ?? null,
      }));
    }
    // Product SPECS = the product's own AUTHORED documents. `product_id` scopes to this product (so a
    // shared workspace doc that happens to sit in the product folder is excluded); `!parse_status`
    // excludes UPLOADED docs — those are the read-only Knowledge base, which lives on its own tab, not
    // here (atlas #654; the user: "product specs are unique to products … knowledge base is just
    // uploaded to give extra info"). `folder_id === rootId` (or outside the subtree) → the tree Root.
    return all
      .filter((d) => d.product_id === pid && !d.parse_status)
      .map((d) => ({
        id: d.id, title: d.title,
        folderId: (!!d.folder_id && d.folder_id !== rootId && subtreeIds.has(d.folder_id)) ? d.folder_id : null,
        parseStatus: null, parseError: null,
      }));
  }, [docsResp, isProduct, subtreeIds, rootId, pid]);
  const tree = treeRoots;
  // Files (uploaded attachments) are reference material — the Knowledge base, not specs. So the
  // product Specs tree shows none of them; the workspace Documents tree shows those in workspace folders.
  const wsFolderIds = useMemo(() => new Set((folders ?? []).map((f) => f.id)), [folders]);
  const scopedFiles = useMemo(
    () => (isProduct
      ? []
      : (wsFiles ?? []).filter((f) => !f.folderId || wsFolderIds.has(f.folderId))),
    [wsFiles, isProduct, wsFolderIds]);

  // Search across docs + files (folders are navigational). Empty query → normal tree.
  const q = query.trim().toLowerCase();
  const matches = useMemo(() => {
    if (!q) return null;
    const docHits = documents
      .filter((d) => (d.title || 'Untitled').toLowerCase().includes(q))
      .map((d) => ({ kind: 'doc' as const, id: d.id, name: d.title || 'Untitled' }));
    const fileHits = scopedFiles
      .filter((f) => f.name.toLowerCase().includes(q))
      .map((f) => ({ kind: 'file' as const, id: f.id, name: f.name }));
    return [...docHits, ...fileHits];
  }, [q, documents, scopedFiles]);

  // Manager-only folder management, wired to the workspace folder endpoints (parity with the
  // repo tree's built-in menu, which targets repo endpoints the workspace scope doesn't have).
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
    qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
    qc.invalidateQueries({ queryKey: ['ws-files', slug] });
  };
  // `parentId` is '' (or null) for the Root row. Workspace mode makes it a top-level folder (parent
  // omitted); product mode nests it under the product's Documents folder so it inherits product_id.
  const onNewSubfolder = canManage ? async (parentId: string | null) => {
    const parent = isProduct ? (parentId || rootId) : parentId;
    if (isProduct && !parent) return;   // product with no folder yet — nothing to nest under
    const name = (await prompt({ title: parent ? 'New subfolder' : 'New folder', label: 'Folder name', confirmText: 'Create' }))?.trim();
    if (!name) return;
    apiFetch(`/workspaces/${slug}/folders`, {
      method: 'POST',
      body: JSON.stringify(parent ? { name, parent_id: parent } : { name }),
    })
      .then(() => { toast.success(parent ? 'Subfolder created' : 'Folder created'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to create folder'));
  } : undefined;

  // New document IN a folder (null = Root). Workspace mode creates at the library root; product mode
  // homes it on the product (product_id + the folder, defaulting to the product's Documents folder).
  const onNewDoc = canManage ? async (folderId: string | null) => {
    const title = (await prompt({
      title: isProduct ? 'New spec' : 'New document',
      label: isProduct ? 'Spec title' : 'Document title',
      defaultValue: 'Untitled', placeholder: 'Untitled', confirmText: 'Create',
    }))?.trim();
    if (!title) return;
    const body = isProduct
      ? { title, product_id: pid, folder_id: folderId ?? rootId }
      : { title, folder_id: folderId || null };
    apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
      method: 'POST', body: JSON.stringify(body),
    })
      .then((d) => {
        toast.success(isProduct ? 'Spec created' : 'Document created');
        invalidate();
        if (d?.id) onSelectDoc?.(d.id);
      })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to create document'));
  } : undefined;

  // Upload INTO a folder (null = Root). apiFetch forces JSON, so this posts FormData with the same
  // auth header — the workspace files endpoint takes an optional `folder_id`. Product Specs omit
  // upload entirely: uploaded files are reference material (the Knowledge base), not specs.
  const onUploadTo = canManage && !isProduct ? (folderId: string | null) => {
    uploadFolderRef.current = folderId;
    uploadInputRef.current?.click();
  } : undefined;

  const doUpload = async (file: File) => {
    const dest = isProduct ? (uploadFolderRef.current ?? rootId) : uploadFolderRef.current;
    try {
      const fd = new FormData();
      fd.append('file', file);
      if (dest) fd.append('folder_id', dest);
      if (isProduct && pid) fd.append('product_id', pid);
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
      invalidate();
    } catch (e: unknown) {
      toast.error((e as Error)?.message || 'Upload failed');
    }
  };

  const onRenameFile = canManage ? async (id: string, current: string) => {
    const name = (await prompt({ title: 'Rename file', label: 'File name', defaultValue: current, confirmText: 'Rename' }))?.trim();
    if (!name || name === current) return;
    apiFetch(`/workspaces/${slug}/files/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) })
      .then(() => { toast.success('File renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename file'));
  } : undefined;
  // Product mode remaps a drop on "Root" (null) back to the product's Documents folder — a bare null
  // would move the item to the WORKSPACE root while it keeps its product_id, hiding it from both trees.
  const onMoveFile = canManage ? (id: string, destFolderId: string | null) => {
    const dest = isProduct ? (destFolderId ?? rootId) : destFolderId;
    apiFetch(`/workspaces/${slug}/files/${id}`, { method: 'PATCH', body: JSON.stringify({ folder_id: dest }) })
      .then(() => { toast.success('File moved'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to move file'));
  } : undefined;
  const onDeleteFile = canManage ? async (id: string, name: string) => {
    if (!(await confirm({ title: 'Delete file', description: `“${name}” will be permanently deleted. This cannot be undone.`, confirmText: 'Delete', destructive: true }))) return;
    apiFetch(`/workspaces/${slug}/files/${id}`, { method: 'DELETE' })
      .then(() => { toast.success('File deleted'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to delete file'));
  } : undefined;
  const onRenameFolder = canManage ? async (id: string, current: string) => {
    const name = (await prompt({ title: 'Rename folder', label: 'Folder name', defaultValue: current, confirmText: 'Rename' }))?.trim();
    if (!name || name === current) return;
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) })
      .then(() => { toast.success('Folder renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename folder'));
  } : undefined;
  const onDeleteFolder = canManage ? async (id: string, name: string) => {
    if (!(await confirm({ title: 'Delete folder', description: `“${name}” and everything inside it will be permanently deleted. This cannot be undone.`, confirmText: 'Delete', destructive: true }))) return;
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'DELETE' })
      .then(() => { toast.success('Folder deleted'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to delete folder'));
  } : undefined;
  const onMoveFolder = canManage ? (id: string, destFolderId: string | null) => {
    const dest = isProduct ? (destFolderId ?? rootId) : destFolderId;
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ parent_id: dest }) })
      .then(() => { toast.success('Folder moved'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to move folder'));
  } : undefined;
  const onMergeFolder = canManage ? (sourceId: string, targetId: string) => {
    apiFetch(`/workspaces/${slug}/folders/${sourceId}/merge?into=${targetId}`, { method: 'POST' })
      .then(() => { toast.success('Folder merged'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to merge folder'));
  } : undefined;

  const onRenameDoc = canManage ? async (id: string, current: string) => {
    const title = (await prompt({ title: isProduct ? 'Rename spec' : 'Rename document', label: 'Title', defaultValue: current, confirmText: 'Rename' }))?.trim();
    if (!title || title === current) return;
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
      .then(() => { toast.success('Document renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename document'));
  } : undefined;
  const onMoveDoc = canManage ? (id: string, destFolderId: string | null) => {
    const dest = isProduct ? (destFolderId ?? rootId) : destFolderId;
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ folder_id: dest }) })
      .then(() => { toast.success('Document moved'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to move document'));
  } : undefined;
  // Re-parse an uploaded doc (#650/#652) — optional parser override (ai|docling). Any member (the
  // endpoint gates on workspace access).
  const onReparseDoc = (id: string, title: string, parser?: string) => {
    const qs = parser ? `?parser=${parser}` : '';
    apiFetch(`/workspaces/${slug}/documents/${id}/reparse${qs}`, { method: 'POST' })
      .then(() => { toast.success(`Re-parsing “${title}”${parser === 'ai' ? ' with AI' : ''}…`); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Re-parse failed'));
  };
  const onDeleteDoc = canManage ? async (id: string, name: string) => {
    if (!(await confirm({ title: isProduct ? 'Delete spec' : 'Delete document', description: `“${name}” will be permanently deleted. This cannot be undone.`, confirmText: 'Delete', destructive: true }))) return;
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'DELETE' })
      .then(() => {
        toast.success('Document deleted');
        if (activeDocId === id) onSelectDoc?.('');  // clear the right pane if the open doc is gone
        invalidate();
      })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to delete document'));
  } : undefined;

  if (lf || ld) {
    return (
      <div className="flex items-center justify-center py-8 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    );
  }

  return (
    <>
      <div className="relative mb-2">
        <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={isProduct ? 'Search specs…' : 'Search documents…'}
          className="h-8 pl-7 pr-7 text-sm"
        />
        {query && (
          <button
            type="button"
            onClick={() => setQuery('')}
            className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:bg-muted"
            aria-label="Clear search"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {matches ? (
        matches.length === 0 ? (
          <p className="px-1 py-6 text-center text-xs text-muted-foreground">
            No matches for “{query.trim()}”.
          </p>
        ) : (
          <div className="space-y-0.5">
            <div className="px-1 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/70">
              {matches.length} result{matches.length === 1 ? '' : 's'}
            </div>
            {matches.map((m) => (
              <button
                key={`${m.kind}-${m.id}`}
                type="button"
                onClick={() => { if (m.kind === 'doc') onSelectDoc?.(m.id); }}
                className={`flex w-full items-center gap-1.5 rounded-md px-1 py-1 text-left text-sm transition-colors ${
                  m.kind === 'doc' ? 'hover:bg-muted/50' : 'cursor-default opacity-70'
                } ${activeDocId === m.id ? 'bg-accent text-accent-foreground' : ''}`}
                title={m.kind === 'file' ? 'Uploaded attachment' : undefined}
              >
                {m.kind === 'doc'
                  ? <FileText className="h-4 w-4 shrink-0 text-primary" />
                  : <File className="h-4 w-4 shrink-0 text-muted-foreground" />}
                <span className="truncate">{m.name}</span>
              </button>
            ))}
          </div>
        )
      ) : (
        <DocumentsTreeView
          folders={tree}
          documents={documents}
          files={scopedFiles}
          owner={slug}
          repo={slug}
          linkBase={`/workspaces/${slug}/docs`}
          fileDownloadBase={`/workspaces/${slug}/files`}
          readOnly
          activeDocId={activeDocId}
          onSelectDoc={onSelectDoc}
          onShareDoc={canShare ? (id, title) => setShareTarget({ kind: 'document', id, title }) : undefined}
          onShareFolder={canShare ? (id, name) => setShareTarget({ kind: 'folder', id, title: name }) : undefined}
          onFolderGraph={(id, name) => setGraphTarget({ id, name })}
          onNewSubfolder={onNewSubfolder}
          onRenameFolder={onRenameFolder}
          onDeleteFolder={onDeleteFolder}
          onMoveFolder={onMoveFolder}
          onMergeFolder={onMergeFolder}
          onRenameDoc={onRenameDoc}
          onMoveDoc={onMoveDoc}
          onDeleteDoc={onDeleteDoc}
          onReparseDoc={onReparseDoc}
          onNewDoc={onNewDoc}
          onUploadTo={onUploadTo}
          onRenameFile={onRenameFile}
          onMoveFile={onMoveFile}
          onDeleteFile={onDeleteFile}
          onSelectRoot={onSelectRoot}
        />
      )}
      <input
        ref={uploadInputRef}
        type="file"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void doUpload(f);
          e.target.value = '';   // allow re-selecting the same file
        }}
      />
      <WorkspaceShareDialog slug={slug} target={shareTarget} onClose={() => setShareTarget(null)} />
      <RichKgDialog wsSlug={slug} folderId={graphTarget?.id ?? null} folderName={graphTarget?.name}
        open={graphTarget !== null} onOpenChange={(o) => { if (!o) setGraphTarget(null); }} />
      {dialogNode}
    </>
  );
}
