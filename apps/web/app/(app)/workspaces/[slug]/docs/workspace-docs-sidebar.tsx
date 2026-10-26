'use client';

/**
 * Workspace docs explorer sidebar (atlas #437) — the repo `DocsSidebar` equivalent for the
 * workspace scope. Fetches the workspace's folders + documents, builds the folder tree (the
 * workspace API returns a FLAT folder list), and renders the shared `DocumentsTreeView` in
 * read-only nav mode with a workspace `linkBase`, so the Documents view is tree-left + spec-right
 * like the project Specs tab without the repo-only actions.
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

interface WsFolder { id: string; name: string; parent_id: string | null; path?: string | null }
interface WsDoc { id: string; title: string; folder_id: string | null;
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

export function WorkspaceDocsSidebar({
  slug, activeDocId, onSelectDoc, canManage = false, canShare = false, onSelectRoot,
}: {
  slug: string; activeDocId?: string | null; onSelectDoc?: (id: string) => void;
  // canManage = workspace member (folder/doc/file CRUD). canShare = owner/admin (grants).
  canManage?: boolean; canShare?: boolean;
  onSelectRoot?: () => void;
}) {
  const qc = useQueryClient();
  const { prompt, confirm, node: dialogNode } = useDialogs();
  const uploadInputRef = useRef<HTMLInputElement | null>(null);
  const uploadFolderRef = useRef<string | null>(null);
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);
  const [graphTarget, setGraphTarget] = useState<{ id: string; name: string } | null>(null);   // #670
  const [query, setQuery] = useState('');
  const docsUrl = `/workspaces/${slug}/documents`;
  const foldersUrl = `/workspaces/${slug}/folders`;
  const docsKey = ['ws-docs', slug];
  const foldersKey = ['ws-folders', slug];
  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: WsDoc[] }>(
    docsKey, docsUrl,
    // Poll while any upload is still parsing (#650) so the "Parsing…" badge clears itself, then stop.
    { refetchInterval: (q: any) =>
        (q?.state?.data?.documents?.some((d: WsDoc) => d.parse_status === 'parsing') ? 4000 : false) });
  const { data: folders, isLoading: lf } = useApiQuery<WsFolder[]>(foldersKey, foldersUrl);
  const { data: wsFiles } = useApiQuery<WsFile[]>(
    ['ws-files', slug], `/workspaces/${slug}/files`);

  const scopedFolders = useMemo(() => folders ?? [], [folders]);
  const fullTree = useMemo(() => buildTree(scopedFolders, docsResp?.documents ?? []), [scopedFolders, docsResp]);

  const documents = useMemo(() => (docsResp?.documents ?? []).map((d) => ({
    id: d.id, title: d.title, folderId: d.folder_id ?? null,
    parseStatus: d.parse_status ?? null, parseError: d.parse_error ?? null,
  })), [docsResp]);
  const tree = fullTree;
  // Files (uploaded attachments) in workspace folders (or the root).
  const wsFolderIds = useMemo(() => new Set((folders ?? []).map((f) => f.id)), [folders]);
  const scopedFiles = useMemo(
    () => (wsFiles ?? []).filter((f) => !f.folderId || wsFolderIds.has(f.folderId)),
    [wsFiles, wsFolderIds]);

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
  // `parentId` is '' (or null) for the Root row → a top-level folder (parent omitted).
  const onNewSubfolder = canManage ? async (parentId: string | null) => {
    const parent = parentId;
    const name = (await prompt({ title: parent ? 'New subfolder' : 'New folder', label: 'Folder name', confirmText: 'Create' }))?.trim();
    if (!name) return;
    apiFetch(`/workspaces/${slug}/folders`, {
      method: 'POST',
      body: JSON.stringify(parent ? { name, parent_id: parent } : { name }),
    })
      .then(() => { toast.success(parent ? 'Subfolder created' : 'Folder created'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to create folder'));
  } : undefined;

  // New document IN a folder (null = the library root).
  const onNewDoc = canManage ? async (folderId: string | null) => {
    const title = (await prompt({
      title: 'New document',
      label: 'Document title',
      defaultValue: 'Untitled', placeholder: 'Untitled', confirmText: 'Create',
    }))?.trim();
    if (!title) return;
    const body = { title, folder_id: folderId || null };
    apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
      method: 'POST', body: JSON.stringify(body),
    })
      .then((d) => {
        toast.success('Document created');
        invalidate();
        if (d?.id) onSelectDoc?.(d.id);
      })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to create document'));
  } : undefined;

  // Upload INTO a folder (null = Root). apiFetch forces JSON, so this posts FormData with the same
  // auth header — the workspace files endpoint takes an optional `folder_id`.
  const onUploadTo = canManage ? (folderId: string | null) => {
    uploadFolderRef.current = folderId;
    uploadInputRef.current?.click();
  } : undefined;

  const doUpload = async (file: File) => {
    const dest = uploadFolderRef.current;
    try {
      const fd = new FormData();
      fd.append('file', file);
      if (dest) fd.append('folder_id', dest);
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
  const onMoveFile = canManage ? (id: string, destFolderId: string | null) => {
    const dest = destFolderId;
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
    const dest = destFolderId;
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
    const title = (await prompt({ title: 'Rename document', label: 'Title', defaultValue: current, confirmText: 'Rename' }))?.trim();
    if (!title || title === current) return;
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
      .then(() => { toast.success('Document renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename document'));
  } : undefined;
  const onMoveDoc = canManage ? (id: string, destFolderId: string | null) => {
    const dest = destFolderId;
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
    if (!(await confirm({ title: 'Delete document', description: `“${name}” will be permanently deleted. This cannot be undone.`, confirmText: 'Delete', destructive: true }))) return;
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
          placeholder="Search documents…"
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
