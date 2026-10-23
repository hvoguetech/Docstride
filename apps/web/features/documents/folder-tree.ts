/**
 * Workspace folders → the nested tree the Explorer (DocumentsTreeView) renders. The workspace API
 * returns a FLAT folder list, so children are attached here and each folder gets its direct
 * document count.
 */

export interface WsFolder { id: string; name: string; parent_id: string | null; path?: string | null }
export interface WsDoc { id: string; title: string; folder_id: string | null; artifact_kind?: string | null }
export interface FolderNode {
  id: string; name: string; path: string; parentId: string | null;
  documentCount: number; children: FolderNode[];
}

export function buildTree(flat: WsFolder[], docs: WsDoc[]): FolderNode[] {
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
