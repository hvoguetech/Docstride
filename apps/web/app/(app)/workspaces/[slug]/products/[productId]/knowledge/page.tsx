'use client';

// Product · Knowledge — the product's knowledge base: a folderized tree of docs + files (reusing the
// shared DocumentsTreeView, scoped to the product's own folder subtree), the connected repositories
// that ground it, and the confirmed Product Model as a section. Users can create folders, upload
// files, rename/move/delete — like the workspace Documents explorer, but confined to this product.
// Specs authored in the editor retrieve against this knowledge.

import { useMemo, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { DocumentsTreeView } from '@/app/(app)/[owner]/[repo]/docs/documents-tree-view';
import { RichKgDialog } from '@/components/governance/rich-kg-view';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import { Boxes, Loader2, Sparkles, CheckCircle2, FolderPlus, Upload, GitBranch, FolderOpen } from 'lucide-react';
import { ModelView } from '../../product-model-view';
import { ModelDraftEditor } from '../../product-model-draft-editor';
import { RepoChip, Panel } from '../../product-shared';
import { useProductCtx } from '../product-context';

interface WsFolder { id: string; name: string; parent_id: string | null; path?: string | null; product_id?: string | null }
interface WsDoc { id: string; title: string; folder_id: string | null; parse_status?: string | null; parse_error?: string | null }
interface WsFile { id: string; name: string; folderId: string | null; mimeType: string }
interface FolderNode { id: string; name: string; path: string; parentId: string | null; documentCount: number; children: FolderNode[] }

function buildTree(flat: WsFolder[], docs: WsDoc[]): FolderNode[] {
  const byId = new Map<string, FolderNode>();
  flat.forEach((f) => byId.set(f.id, {
    id: f.id, name: f.name, path: f.path ?? '', parentId: f.parent_id ?? null, documentCount: 0, children: [],
  }));
  docs.forEach((d) => { const n = d.folder_id ? byId.get(d.folder_id) : null; if (n) n.documentCount += 1; });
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
export default function ProductKnowledgePage() {
  const { slug, productId, product, refetch } = useProductCtx();
  const canManage = !!product.my_role;
  const rootId = product.folder_id || null;
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [uploading, setUploading] = useState(false);
  const [graphTarget, setGraphTarget] = useState<{ id: string; name: string } | null>(null);
  const repos = product.projects ?? [];

  const { data: docsResp, isLoading: ld } = useApiQuery<{ documents: WsDoc[] }>(
    ['ws-docs', slug], `/workspaces/${slug}/documents`,
    { refetchInterval: (q: any) => (q?.state?.data?.documents?.some((d: WsDoc) => d.parse_status === 'parsing') ? 4000 : false) });
  const { data: folders, isLoading: lf } = useApiQuery<WsFolder[]>(['ws-folders', slug], `/workspaces/${slug}/folders`);
  const { data: wsFiles } = useApiQuery<WsFile[]>(['ws-files', slug], `/workspaces/${slug}/files`);

  // Folders owned by this product (pivot: folders.product_id). The product root maps to the tree's
  // "root"; its subfolders nest under it. product_id is set on the root + inherited by descendants.
  const productFolders = useMemo(() => (folders ?? []).filter((f) => f.product_id === productId), [folders, productId]);
  const fullTree = useMemo(() => buildTree(productFolders, docsResp?.documents ?? []), [productFolders, docsResp]);
  const productRoot = useMemo(() => (rootId ? findNode(fullTree, rootId) : null), [fullTree, rootId]);
  const subtreeIds = useMemo(() => new Set(productFolders.map((f) => f.id)), [productFolders]);

  // Docs/files physically inside the product's folder subtree; the product root maps to the tree's
  // "root" (null) so its own items sit at the top, its subfolders nest under it.
  const documents = useMemo(() => (docsResp?.documents ?? [])
    .filter((d) => d.folder_id && subtreeIds.has(d.folder_id))
    .map((d) => ({ id: d.id, title: d.title, folderId: d.folder_id === rootId ? null : d.folder_id,
      parseStatus: d.parse_status ?? null, parseError: d.parse_error ?? null })),
    [docsResp, subtreeIds, rootId]);
  const files = useMemo(() => (wsFiles ?? [])
    .filter((f) => f.folderId && subtreeIds.has(f.folderId))
    .map((f) => ({ ...f, folderId: f.folderId === rootId ? null : f.folderId })),
    [wsFiles, subtreeIds, rootId]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
    qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
    qc.invalidateQueries({ queryKey: ['ws-files', slug] });
  };

  // Folder/doc management — wired to the workspace endpoints, exactly like the Documents explorer.
  const mk = (fn: (...a: any[]) => Promise<any>) => (canManage ? fn : undefined);
  const onNewSubfolder = mk((parentId: string) => {
    // The tree's Root row passes '' — in this scope that means the product's own knowledge folder.
    const parent = parentId || rootId;
    if (!parent) return Promise.resolve();
    const name = window.prompt('New subfolder name:')?.trim(); if (!name) return Promise.resolve();
    return apiFetch(`/workspaces/${slug}/folders`, { method: 'POST', body: JSON.stringify({ name, parent_id: parent }) })
      .then(() => { toast.success('Subfolder created'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to create subfolder'));
  });
  const onRenameFolder = mk((id: string, current: string) => {
    const name = window.prompt('Rename folder:', current)?.trim(); if (!name || name === current) return Promise.resolve();
    return apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) })
      .then(() => { toast.success('Folder renamed'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to rename folder'));
  });
  const onDeleteFolder = mk((id: string, name: string) => {
    if (!window.confirm(`Delete folder "${name}" and its contents? This cannot be undone.`)) return Promise.resolve();
    return apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'DELETE' })
      .then(() => { toast.success('Folder deleted'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to delete folder'));
  });
  // `dest ?? rootId`, NOT `dest`. The tree's "Root" is a fiction here: this page remaps
  // `folder_id === rootId` to null so the product's own knowledge folder reads as the tree root.
  // Passing that null through would reparent the folder to the WORKSPACE root while it keeps its
  // product_id — which excludes it from `?scope=workspace` AND from productRoot.children, i.e. the
  // folder and everything under it vanishes from both trees with no way back.
  const onMoveFolder = mk((id: string, dest: string | null) =>
    apiFetch(`/workspaces/${slug}/folders/${id}`, { method: 'PATCH', body: JSON.stringify({ parent_id: dest ?? rootId }) })
      .then(() => { toast.success('Folder moved'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to move folder')));
  const onMergeFolder = mk((sourceId: string, targetId: string) =>
    apiFetch(`/workspaces/${slug}/folders/${sourceId}/merge?into=${targetId}`, { method: 'POST' })
      .then(() => { toast.success('Folder merged'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to merge folder')));
  const onRenameDoc = mk((id: string, current: string) => {
    const title = window.prompt('Rename document:', current)?.trim(); if (!title || title === current) return Promise.resolve();
    return apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ title }) })
      .then(() => { toast.success('Document renamed'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to rename document'));
  });
  // Same root remap as onMoveFolder — "Root" means the product's knowledge folder, not null.
  const onMoveDoc = mk((id: string, dest: string | null) =>
    apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'PATCH', body: JSON.stringify({ folder_id: dest ?? rootId }) })
      .then(() => { toast.success('Document moved'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to move document')));
  const onDeleteDoc = mk((id: string, name: string) => {
    if (!window.confirm(`Delete document "${name}"? This cannot be undone.`)) return Promise.resolve();
    return apiFetch(`/workspaces/${slug}/documents/${id}`, { method: 'DELETE' })
      .then(() => { toast.success('Document deleted'); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Failed to delete document'));
  });
  const onReparseDoc = (id: string, title: string, parser?: string) =>
    apiFetch(`/workspaces/${slug}/documents/${id}/reparse${parser ? `?parser=${parser}` : ''}`, { method: 'POST' })
      .then(() => { toast.success(`Re-parsing “${title}”…`); invalidate(); })
      .catch((e: any) => toast.error(e?.message || 'Re-parse failed'));

  // Which folder the pending file-picker upload targets (null → the product's knowledge root).
  const uploadFolderRef = useRef<string | null>(null);

  async function newRootFolder() {
    if (!rootId) return;
    const name = window.prompt('New folder name:')?.trim(); if (!name) return;
    try {
      await apiFetch(`/workspaces/${slug}/folders`, { method: 'POST', body: JSON.stringify({ name, parent_id: rootId }) });
      toast.success('Folder created'); invalidate();
    } catch (e: any) { toast.error(e?.message || 'Failed to create folder'); }
  }
  async function uploadFiles(list: FileList | null, folderId?: string | null) {
    const dest = folderId || rootId;
    if (!list?.length || !dest) return;
    setUploading(true);
    const token = getToken();
    const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    for (const file of Array.from(list)) {
      const fd = new FormData();
      fd.append('file', file); fd.append('product_id', productId); fd.append('folder_id', dest);
      try {
        const r = await fetch(`${API_URL}/api/v1/workspaces/${slug}/documents/from-upload`, { method: 'POST', headers: auth, body: fd });
        if (!r.ok) { toast.error(`Couldn't read “${file.name}”${r.status === 413 ? ' — over 5 MB' : ''}.`); continue; }
      } catch { toast.error(`Upload failed for “${file.name}”.`); }
    }
    setUploading(false); invalidate();
    if (fileRef.current) fileRef.current.value = '';
  }

  const draft = product.model_draft;
  const confirmed = product.model;
  const [text, setText] = useState('');
  const [onboarding, setOnboarding] = useState(false);
  async function onboard() {
    if (!text.trim() || onboarding) return;
    setOnboarding(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/onboard`, { method: 'POST', body: JSON.stringify({ text: text.trim() }) });
      setText(''); await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not draft a model from that doc'); }
    finally { setOnboarding(false); }
  }

  return (
    <div className="space-y-5">
      {/* Connected repositories — the code that grounds this product's knowledge */}
      {repos.length > 0 && (
        <Panel title={<span className="inline-flex items-center gap-2"><GitBranch className="h-4 w-4" /> Connected repositories</span>}
          meta={`${repos.length} repo${repos.length === 1 ? '' : 's'}`}>
          <div className="flex flex-wrap gap-2 px-4 py-3.5">
            {repos.map((r) => <RepoChip key={r.id} repo={r} />)}
          </div>
        </Panel>
      )}

      {/* The folderized knowledge base */}
      <Panel
        title={<span className="inline-flex items-center gap-2"><FolderOpen className="h-4 w-4" /> Knowledge base</span>}
        action={canManage && rootId ? (
          <div className="flex items-center gap-2">
            <input ref={fileRef} type="file" multiple className="hidden"
              onChange={(e) => { const dest = uploadFolderRef.current; uploadFolderRef.current = null; uploadFiles(e.target.files, dest); }} />
            <Button variant="outline" size="sm" onClick={newRootFolder} className="gap-1.5"><FolderPlus className="h-3.5 w-3.5" /> New folder</Button>
            {/* Clear the pending folder first: cancelling a folder row's "Upload File" picker leaves
                uploadFolderRef set (onChange never fires), and this button shares that input. */}
            <Button variant="outline" size="sm" disabled={uploading} className="gap-1.5"
              onClick={() => { uploadFolderRef.current = null; fileRef.current?.click(); }}>
              {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />} Upload
            </Button>
          </div>
        ) : undefined}
      >
        <div className="px-3 py-3">
          {!rootId ? (
            <p className="px-2 py-6 text-center text-sm text-muted-foreground">This product has no knowledge folder yet.</p>
          ) : (lf || ld) ? (
            <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : (productRoot && (productRoot.children.length || documents.length || files.length)) ? (
            <DocumentsTreeView
              folders={productRoot.children}
              documents={documents}
              files={files}
              owner={slug}
              repo={slug}
              linkBase={`/workspaces/${slug}/docs`}
              fileDownloadBase={`/workspaces/${slug}/files`}
              readOnly
              onFolderGraph={(id, name) => setGraphTarget({ id, name })}
              onNewSubfolder={onNewSubfolder}
              onUploadTo={canManage && rootId ? (folderId) => { uploadFolderRef.current = folderId; fileRef.current?.click(); } : undefined}
              onRenameFolder={onRenameFolder}
              onDeleteFolder={onDeleteFolder}
              onMoveFolder={onMoveFolder}
              onMergeFolder={onMergeFolder}
              onRenameDoc={onRenameDoc}
              onMoveDoc={onMoveDoc}
              onDeleteDoc={onDeleteDoc}
              onReparseDoc={onReparseDoc}
            />
          ) : (
            <p className="px-2 py-6 text-center text-sm text-muted-foreground">
              No knowledge yet. {canManage ? 'Add a folder or upload files to build this product’s knowledge base.' : ''}
            </p>
          )}
        </div>
      </Panel>

      {/* Product Model — the validated understanding, kept as a section of Knowledge */}
      {(confirmed || draft) ? (
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2 text-base"><Boxes className="h-4 w-4" /> Product Model</CardTitle>
              {confirmed && product.model_confirmed_at
                ? <Badge variant="secondary" className="gap-1"><CheckCircle2 className="h-3 w-3" /> confirmed</Badge>
                : draft ? <Badge variant="outline" className="text-[10px]">draft — not yet confirmed</Badge> : null}
            </div>
            <CardDescription>The validated understanding of this product — the spine everything grounds against.</CardDescription>
          </CardHeader>
          <CardContent>
            {draft ? <ModelDraftEditor slug={slug} productId={productId} draft={draft} onChanged={refetch} />
              : confirmed ? <ModelView m={confirmed} /> : null}
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base"><Sparkles className="h-4 w-4" /> Onboard a Product Model</CardTitle>
            <CardDescription>Paste a PRD / README / wiki export. We&apos;ll draft the Product Model and reflect it back for you to confirm.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} placeholder="Paste the product document here…" />
            <div className="flex justify-end">
              <Button onClick={onboard} disabled={onboarding || !text.trim()} className="gap-1.5">
                {onboarding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Understand this
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <RichKgDialog wsSlug={slug} folderId={graphTarget?.id ?? null} folderName={graphTarget?.name}
        open={graphTarget !== null} onOpenChange={(o) => { if (!o) setGraphTarget(null); }} />
    </div>
  );
}
