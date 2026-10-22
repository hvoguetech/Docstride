'use client';

/**
 * Self-contained explorer sidebar — fetches folders/documents/files and renders the
 * DocumentsTreeView. Used on the document detail page so the tree sits beside the editor
 * (Spec Workspace Phase 1), without duplicating the list page's data prep.
 */

import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { DocumentsTreeView } from './documents-tree-view';
import { Loader2 } from 'lucide-react';

interface ApiFolder {
  id: string; name: string; path: string; parent_id: string | null;
  document_count?: number; children?: ApiFolder[];
}
interface ApiDoc { id: string; title: string; folder_id: string | null; artifact_kind?: string | null; }
interface ApiFile { id: string; name: string; mimeType?: string; folderId: string | null; }

interface FolderNode {
  id: string; name: string; path: string; parentId: string | null;
  documentCount: number; children: FolderNode[];
}

function mapFolder(f: ApiFolder): FolderNode {
  return {
    id: f.id, name: f.name, path: f.path,
    parentId: f.parent_id ?? null,
    documentCount: f.document_count ?? 0,
    children: (f.children || []).map(mapFolder),
  };
}

export function DocsSidebar({ owner, repo, activeDocId }: { owner: string; repo: string; activeDocId?: string | null }) {
  const { data: folders, isLoading: lf } = useApiQuery<ApiFolder[]>(
    queryKeys.folders.list(owner, repo), `/repos/${owner}/${repo}/folders`);
  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: ApiDoc[] }>(
    queryKeys.docs.list(owner, repo), `/repos/${owner}/${repo}/documents`);
  const { data: files } = useApiQuery<ApiFile[]>(
    queryKeys.folders.files(owner, repo), `/repos/${owner}/${repo}/folders/files`);

  if (lf || ld) {
    return (
      <div className="flex items-center justify-center py-8 text-muted-foreground">
        <Loader2 className="h-5 w-5 animate-spin" />
      </div>
    );
  }

  const treeFolders = (folders || []).map(mapFolder);
  const treeDocuments = ((docsResp && docsResp.documents) || []).map((d) => ({
    id: d.id, title: d.title, folderId: d.folder_id ?? null, artifactKind: d.artifact_kind ?? 'markdown',
  }));
  const treeFiles = (files || []).map((f) => ({
    id: f.id, name: f.name, mimeType: f.mimeType || 'unknown', folderId: f.folderId ?? null,
  }));

  return (
    <DocumentsTreeView
      folders={treeFolders}
      documents={treeDocuments}
      files={treeFiles}
      owner={owner}
      repo={repo}
      activeDocId={activeDocId}
    />
  );
}
