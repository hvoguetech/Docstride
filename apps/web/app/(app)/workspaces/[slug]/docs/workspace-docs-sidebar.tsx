'use client';

/**
 * Workspace docs explorer sidebar (atlas #437) — the repo `DocsSidebar` equivalent for the
 * workspace scope. Fetches the workspace's folders + documents, builds the folder tree (the
 * workspace API returns a FLAT folder list), and renders the shared `DocumentsTreeView` in
 * read-only nav mode with a workspace `linkBase`, so the Documents view is tree-left + spec-right
 * like the project Specs tab without the repo-only actions. Adds back the two things the
 * consolidation dropped: a search box over docs/files, and — for managers — a per-folder "…"
 * context menu (share / new subfolder / rename / delete) wired to the workspace folder endpoints.
 */

import { useMemo, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import { useApiQuery } from '@/lib/api-query';
import { DocumentsTreeView } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { WorkspaceShareDialog, type ShareTarget } from '@/app/(app)/documents/share-dialog';
import { RichKgDialog } from '@/components/governance/rich-kg-view';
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

export function WorkspaceDocsSidebar({ slug, activeDocId, onSelectDoc, canManage = false }: {
  slug: string; activeDocId?: string | null; onSelectDoc?: (id: string) => void; canManage?: boolean;
}) {
  const qc = useQueryClient();
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);
  const [graphTarget, setGraphTarget] = useState<{ id: string; name: string } | null>(null);   // #670
  const [query, setQuery] = useState('');
  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: WsDoc[] }>(
    ['ws-docs', slug], `/workspaces/${slug}/documents`,
    // Poll while any upload is still parsing (#650) so the "Parsing…" badge clears itself, then stop.
    { refetchInterval: (q: any) =>
        (q?.state?.data?.documents?.some((d: WsDoc) => d.parse_status === 'parsing') ? 4000 : false) });
  const { data: folders, isLoading: lf } = useApiQuery<WsFolder[]>(
    ['ws-folders', slug], `/workspaces/${slug}/folders`);
  const { data: wsFiles } = useApiQuery<WsFile[]>(
    ['ws-files', slug], `/workspaces/${slug}/files`);

  const documents = useMemo(
    () => (docsResp?.documents ?? []).map((d) => ({
      id: d.id, title: d.title, folderId: d.folder_id ?? null,
      parseStatus: d.parse_status ?? null, parseError: d.parse_error ?? null,
    })),
    [docsResp],
  );
  const tree = useMemo(() => buildTree(folders ?? [], docsResp?.documents ?? []), [folders, docsResp]);

  // Search across docs + files (folders are navigational). Empty query → normal tree.
  const q = query.trim().toLowerCase();
  const matches = useMemo(() => {
    if (!q) return null;
    const docHits = documents
      .filter((d) => (d.title || 'Untitled').toLowerCase().includes(q))
      .map((d) => ({ kind: 'doc' as const, id: d.id, name: d.title || 'Untitled' }));
    const fileHits = (wsFiles ?? [])
      .filter((f) => f.name.toLowerCase().includes(q))
      .map((f) => ({ kind: 'file' as const, id: f.id, name: f.name }));
    return [...docHits, ...fileHits];
  }, [q, documents, wsFiles]);

  // Manager-only folder management, wired to the workspace folder endpoints (parity with the
  // repo tree's built-in menu, which targets repo endpoints the workspace scope doesn't have).
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
    qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
  };
  const onNewSubfolder = canManage ? (parentId: string) => {
    const name = window.prompt('New subfolder name:')?.trim();
    if (!name) return;
    apiFetch(`/workspaces/${slug}/folders`, { method: 'POST', body: JSON.stringify({ name, parent_id: parentId }) })
      .then(() => { toast.success('Subfolder created'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to create subfolder'));
  } : undefined;
  const onRenameFolder = canManage ? (id: string, current: string) => {
    const name = window.prompt('Rename folder:', current)?.trim();
    if (!name || name === current) return;
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) })
      .then(() => { toast.success('Folder renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename folder'));
  } : undefined;
  const onDeleteFolder = canManage ? (id: string, name: string) => {
    if (!window.confirm(`Delete folder "${name}" and its contents? This cannot be undone.`)) return;
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'DELETE' })
      .then(() => { toast.success('Folder deleted'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to delete folder'));
  } : undefined;
  const onMoveFolder = canManage ? (id: string, destFolderId: string | null) => {
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ parent_id: destFolderId }) })
      .then(() => { toast.success('Folder moved'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to move folder'));
  } : undefined;
  const onMergeFolder = canManage ? (sourceId: string, targetId: string) => {
    apiFetch(`/workspaces/${slug}/folders/${sourceId}/merge?into=${targetId}`, { method: 'POST' })
      .then(() => { toast.success('Folder merged'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to merge folder'));
  } : undefined;

  const onRenameDoc = canManage ? (id: string, current: string) => {
    const title = window.prompt('Rename document:', current)?.trim();
    if (!title || title === current) return;
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
      .then(() => { toast.success('Document renamed'); invalidate(); })
      .catch((e: unknown) => toast.error((e as Error)?.message || 'Failed to rename document'));
  } : undefined;
  const onMoveDoc = canManage ? (id: string, destFolderId: string | null) => {
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ folder_id: destFolderId }) })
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
  const onDeleteDoc = canManage ? (id: string, name: string) => {
    if (!window.confirm(`Delete document "${name}"? This cannot be undone.`)) return;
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
          files={wsFiles ?? []}
          owner={slug}
          repo={slug}
          linkBase={`/workspaces/${slug}/docs`}
          fileDownloadBase={`/workspaces/${slug}/files`}
          readOnly
          activeDocId={activeDocId}
          onSelectDoc={onSelectDoc}
          onShareDoc={canManage ? (id, title) => setShareTarget({ kind: 'document', id, title }) : undefined}
          onShareFolder={canManage ? (id, name) => setShareTarget({ kind: 'folder', id, title: name }) : undefined}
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
        />
      )}
      <WorkspaceShareDialog slug={slug} target={shareTarget} onClose={() => setShareTarget(null)} />
      <RichKgDialog wsSlug={slug} folderId={graphTarget?.id ?? null} folderName={graphTarget?.name}
        open={graphTarget !== null} onOpenChange={(o) => { if (!o) setGraphTarget(null); }} />
    </>
  );
}
