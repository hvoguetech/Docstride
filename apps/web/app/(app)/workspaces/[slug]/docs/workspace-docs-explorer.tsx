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
import { apiFetch, useApi, getToken, API_URL } from '@/lib/use-api';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { ManageAccessDialog } from '@/app/(app)/documents/manage-access-dialog';
import { ScrollText, FolderPlus, Plus, Upload, Loader2, Table, LayoutGrid, FolderTree, FileText } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';
interface Workspace { id: string; slug: string; name?: string }

export function WorkspaceDocsExplorer({ slug, initialDocId = null }: {
  slug: string; initialDocId?: string | null;
}) {
  const router = useRouter();
  const qc = useQueryClient();
  const [selectedId, setSelectedId] = useState<string | null>(initialDocId);
  // Browse mode (the design's table / cards / tree). A deep-linked doc forces tree+reader.
  const [view, setView] = useState<'table' | 'cards' | 'tree'>(initialDocId ? 'tree' : 'table');
  useEffect(() => {
    if (initialDocId) return;
    try { const v = localStorage.getItem('settings.docsView'); if (v === 'table' || v === 'cards' || v === 'tree') setView(v); } catch { /* ignore */ }
  }, [initialDocId]);
  const changeView = (v: 'table' | 'cards' | 'tree') => { setView(v); try { localStorage.setItem('settings.docsView', v); } catch { /* ignore */ } };
  // Every doc click opens the single canonical DocumentView at its own URL.
  const openDoc = (id: string) => router.push(`/workspaces/${slug}/docs/${id}`);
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
    <div className="flex h-screen flex-col bg-card">
      <div className="flex flex-wrap items-center gap-3 border-b border-border px-7 pb-4 pt-6">
        <div className="min-w-0">
          <div className="text-[20px] font-semibold tracking-tight">Documents</div>
          <div className="mt-1 text-[13px] text-muted-foreground">Workspace knowledge — specs, standards &amp; research.</div>
        </div>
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
          <div className="flex items-center gap-0.5 rounded-[9px] bg-muted/60 p-0.5">
            {([['table', Table, 'Table'], ['cards', LayoutGrid, 'Cards'], ['tree', FolderTree, 'Folders']] as const).map(([v, Icon, t]) => (
              <button key={v} title={t} onClick={() => changeView(v)}
                className={cn('flex h-7 w-7 items-center justify-center rounded-[6px] transition-colors', view === v ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground')}>
                <Icon className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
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
            <Plus className="mr-1.5 h-4 w-4" /> New document
          </Button>
        </div>
      </div>

      {view === 'tree' ? (
        <div className="flex min-h-0 flex-1">
          <aside className="w-[280px] shrink-0 overflow-y-auto border-r border-border bg-card p-3">
            <WorkspaceDocsSidebar slug={slug} activeDocId={selectedId} onSelectDoc={openDoc} canManage={isManager} />
          </aside>
          <div className="flex min-w-0 flex-1 items-center justify-center bg-background text-center text-sm text-muted-foreground">
            <div>
              <ScrollText className="mx-auto h-8 w-8 opacity-40" />
              <p className="mt-3">Select a document from the tree to open it.</p>
            </div>
          </div>
        </div>
      ) : (
        <DocsBrowse slug={slug} view={view} onOpen={openDoc} />
      )}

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

interface DocRow { id: string; title?: string | null; readiness?: string | null }
const READINESS_TEXT: Record<string, string> = { agent_ready: 'Approved', in_review: 'In review', draft: 'Draft' };
const pillFor = (r?: string | null) => (r === 'agent_ready' ? 'pill-ok' : r === 'in_review' ? 'pill-warn' : 'pill-muted');

// Full-width document browse — the design's table / cards views over the flat workspace doc list.
// Fields beyond title/readiness aren't exposed by the list endpoint yet, so we render what's there.
function DocsBrowse({ slug, view, onOpen }: { slug: string; view: 'table' | 'cards'; onOpen: (id: string) => void }) {
  const { data, loading } = useApi<{ documents?: DocRow[] }>(`/workspaces/${slug}/documents`);
  const docs = data?.documents ?? [];

  if (loading) {
    return <div className="flex min-h-0 flex-1 items-center justify-center bg-background"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  }
  if (!docs.length) {
    return <div className="flex min-h-0 flex-1 items-center justify-center bg-background text-sm text-muted-foreground">No documents yet.</div>;
  }

  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-background px-8 py-6">
      <div className="mx-auto max-w-[1180px]">
        {view === 'table' ? (
          <>
            <div className="flex items-center gap-3.5 border-b border-border px-3 pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
              <span className="w-[17px] shrink-0" /><span className="flex-1">Name</span><span className="w-[120px] shrink-0">Status</span>
            </div>
            {docs.map((d) => (
              <button key={d.id} onClick={() => onOpen(d.id)}
                className="flex w-full items-center gap-3.5 border-b border-border/60 px-3 py-[15px] text-left transition-colors hover:bg-muted/40">
                <FileText className="h-[17px] w-[17px] shrink-0 text-muted-foreground" />
                <span className="flex-1 truncate text-[14px] font-medium">{d.title || 'Untitled'}</span>
                <span className="w-[120px] shrink-0">
                  {d.readiness && <span className={cn('pill', pillFor(d.readiness))}><span className="dot" />{READINESS_TEXT[d.readiness] ?? d.readiness}</span>}
                </span>
              </button>
            ))}
          </>
        ) : (
          <div className="grid gap-3.5 [grid-template-columns:repeat(auto-fill,minmax(276px,1fr))]">
            {docs.map((d) => (
              <button key={d.id} onClick={() => onOpen(d.id)}
                className="flex flex-col gap-2.5 rounded-[13px] border border-border bg-card p-4 text-left transition-shadow hover:shadow-md">
                <div className="flex items-center gap-2">
                  <FileText className="h-[15px] w-[15px] shrink-0 text-primary" />
                  <span className="flex-1 truncate text-[14px] font-semibold">{d.title || 'Untitled'}</span>
                </div>
                {d.readiness && <span className={cn('pill w-fit', pillFor(d.readiness))}><span className="dot" />{READINESS_TEXT[d.readiness] ?? d.readiness}</span>}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
