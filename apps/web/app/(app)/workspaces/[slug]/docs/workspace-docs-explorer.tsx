'use client';

/**
 * Workspace Documents master-detail (atlas #445) — tree left, spec right, in ONE workspace-scoped
 * page (/workspaces/{slug}/docs, so the workspace is always in the URL). Selecting a document swaps
 * the right pane in place (state, no URL redirect); `initialDocId` deep-links a doc pre-selected.
 * The toolbar carries the actions the old /documents hub had — workspace switch, manage access,
 * new folder, new document — so nothing was lost when /documents became a redirect here.
 */

import { useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { ManageAccessDialog } from '@/app/(app)/documents/manage-access-dialog';
import { ScrollText, FolderPlus, Plus, Upload, Loader2 } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';
import { WorkspaceDocReader } from './workspace-doc-reader';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Workspace { id: string; slug: string; name?: string }

export function WorkspaceDocsExplorer({ slug, initialDocId = null }: {
  slug: string; initialDocId?: string | null;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(initialDocId);
  const [wsList, setWsList] = useState<Workspace[]>([]);
  const [isManager, setIsManager] = useState(false);
  const [folderOpen, setFolderOpen] = useState(false);
  const [folderName, setFolderName] = useState('');
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [docParser, setDocParser] = useState<string>('docling');   // workspace default parser (#652)
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((r) => { if (!cancelled) setWsList(r?.workspaces ?? []); })
      .catch(() => { if (!cancelled) setWsList([]); });
    // Manager probe: GET /doc-grants is owner/admin-only → success means we can manage access.
    apiFetch(`/workspaces/${slug}/doc-grants`)
      .then(() => { if (!cancelled) setIsManager(true); })
      .catch(() => { if (!cancelled) setIsManager(false); });
    apiFetch<{ doc_parser?: string | null }>(`/workspaces/${slug}`)
      .then((w) => { if (!cancelled) setDocParser(w?.doc_parser || 'docling'); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [slug]);

  const setParser = async (p: string) => {
    const prev = docParser;
    setDocParser(p);
    try {
      await apiFetch(`/workspaces/${slug}`, { method: 'PATCH', body: JSON.stringify({ doc_parser: p }) });
      toast.success(`New uploads will be parsed with ${p === 'ai' ? 'AI (Claude — handles scans/complex PDFs)' : 'Docling'}.`);
    } catch (e: any) { setDocParser(prev); toast.error(e?.message || 'Could not update the parser'); }
  };

  const switchWorkspace = (s: string) => {
    if (typeof window !== 'undefined') localStorage.setItem(ACTIVE_WS_KEY, s);
    router.push(`/workspaces/${s}/docs`);
  };

  const createFolder = async () => {
    const name = folderName.trim();
    if (!name) return;
    setBusy(true); setDialogError(null);
    try {
      await apiFetch(`/workspaces/${slug}/folders`, {
        method: 'POST', body: JSON.stringify({ name, parent_id: null }),
      });
      setFolderOpen(false); setFolderName('');
      qc.invalidateQueries({ queryKey: ['ws-folders', slug] });
    } catch (e: unknown) {
      setDialogError((e as Error)?.message || 'Failed to create folder');
    } finally {
      setBusy(false);
    }
  };

  // Multipart upload to the workspace (root folder) — apiFetch forces JSON, so use raw fetch with
  // FormData + the same auth header. Lands as a workspace-scoped FileAsset; refresh the tree's files.
  const uploadFile = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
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

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-3">
        <h1 className="text-lg font-semibold">Documents</h1>
        {wsList.length > 1 && (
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
          {isManager && (
            <label className="flex items-center gap-1 text-xs text-muted-foreground"
              title="Default parser for uploaded PDFs/Word. AI (Claude) handles scanned/complex PDFs, code + OCR; Docling is faster/cheaper. Per-doc Re-parse can override.">
              Parser
              <select value={docParser} onChange={(e) => setParser(e.target.value)}
                className="h-8 rounded-md border bg-background px-2 text-sm" aria-label="Default document parser">
                <option value="docling">Docling</option>
                <option value="ai">AI (Claude)</option>
              </select>
            </label>
          )}
          {isManager && <ManageAccessDialog slug={slug} />}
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
          <Button variant="outline" size="sm" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
            {uploading ? <Loader2 className="mr-1.5 h-4 w-4 animate-spin" /> : <Upload className="mr-1.5 h-4 w-4" />} Upload
          </Button>
          <Button variant="outline" size="sm" onClick={() => { setFolderName(''); setDialogError(null); setFolderOpen(true); }}>
            <FolderPlus className="mr-1.5 h-4 w-4" /> Folder
          </Button>
          <Button size="sm" onClick={() => router.push('/builder?new=workspace')}>
            <Plus className="mr-1.5 h-4 w-4" /> New
          </Button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1 gap-6 px-4 py-4">
        <aside className="w-64 shrink-0 overflow-y-auto border-r pr-4">
          <WorkspaceDocsSidebar slug={slug} activeDocId={selectedId} onSelectDoc={setSelectedId} canManage={isManager} />
        </aside>
        <div className="min-w-0 flex-1 overflow-y-auto">
          {selectedId ? (
            <WorkspaceDocReader slug={slug} docId={selectedId} />
          ) : (
            <div className="flex h-full items-center justify-center text-center text-sm text-muted-foreground">
              <div>
                <ScrollText className="mx-auto h-8 w-8 opacity-40" />
                <p className="mt-3">Select a document from the tree to view it.</p>
              </div>
            </div>
          )}
        </div>
      </div>

      <Dialog open={folderOpen} onOpenChange={(o) => { if (!o) { setFolderOpen(false); setDialogError(null); } }}>
        <DialogContent>
          <DialogHeader><DialogTitle>New folder</DialogTitle></DialogHeader>
          <div className="space-y-3 py-1">
            <div className="space-y-1">
              <Label htmlFor="ws-folder-name">Folder name</Label>
              <Input
                id="ws-folder-name"
                value={folderName}
                onChange={(e) => setFolderName(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !busy) createFolder(); }}
                placeholder="e.g. Architecture"
                autoFocus
              />
            </div>
            {dialogError && <p className="text-sm text-destructive">{dialogError}</p>}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setFolderOpen(false)} disabled={busy}>Cancel</Button>
              <Button onClick={createFolder} disabled={busy || !folderName.trim()}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Create'}
              </Button>
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
