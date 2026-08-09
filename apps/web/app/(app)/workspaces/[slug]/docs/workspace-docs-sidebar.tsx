'use client';

/**
 * Workspace docs explorer sidebar (atlas #437) — the repo `DocsSidebar` equivalent for the
 * workspace scope. Fetches the workspace's folders + documents, builds the folder tree (the
 * workspace API returns a FLAT folder list), and renders the shared `DocumentsTreeView` in
 * read-only nav mode with a workspace `linkBase`, so the Documents view is tree-left + spec-right
 * like the project Specs tab without the repo-only actions.
 */

import { useMemo, useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { DocumentsTreeView } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { WorkspaceShareDialog, type ShareTarget } from '@/app/(app)/documents/share-dialog';
import { Loader2 } from 'lucide-react';

interface WsFolder { id: string; name: string; parent_id: string | null; path?: string | null }
interface WsDoc { id: string; title: string; folder_id: string | null }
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
  const [shareTarget, setShareTarget] = useState<ShareTarget | null>(null);
  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: WsDoc[] }>(
    ['ws-docs', slug], `/workspaces/${slug}/documents`);
  const { data: folders, isLoading: lf } = useApiQuery<WsFolder[]>(
    ['ws-folders', slug], `/workspaces/${slug}/folders`);
  const { data: wsFiles } = useApiQuery<WsFile[]>(
    ['ws-files', slug], `/workspaces/${slug}/files`);

  const documents = useMemo(
    () => (docsResp?.documents ?? []).map((d) => ({ id: d.id, title: d.title, folderId: d.folder_id ?? null })),
    [docsResp],
  );
  const tree = useMemo(() => buildTree(folders ?? [], docsResp?.documents ?? []), [folders, docsResp]);

  if (lf || ld) {
    return (
      <div className="flex items-center justify-center py-8 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    );
  }

  return (
    <>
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
      />
      <WorkspaceShareDialog slug={slug} target={shareTarget} onClose={() => setShareTarget(null)} />
    </>
  );
}
