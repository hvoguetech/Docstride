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
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { ScrollText, Plus, Upload, Loader2, Table, LayoutGrid, FolderTree } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';
import { DocumentsListing } from './documents-listing';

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
  const [uploading, setUploading] = useState(false);
  const [meta, setMeta] = useState<{ total: number } | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ workspaces: Workspace[] }>('/workspaces')
      .then((r) => { if (!cancelled) setWsList(r?.workspaces ?? []); })
      .catch(() => { if (!cancelled) setWsList([]); });
    // Manager probe: GET /doc-grants is owner/admin-only → success means we can manage the tree sidebar.
    apiFetch(`/workspaces/${slug}/doc-grants`)
      .then(() => { if (!cancelled) setIsManager(true); })
      .catch(() => { if (!cancelled) setIsManager(false); });
    return () => { cancelled = true; };
  }, [slug]);

  const switchWorkspace = (s: string) => {
    if (typeof window !== 'undefined') localStorage.setItem(ACTIVE_WS_KEY, s);
    router.push(`/workspaces/${s}/docs`);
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
          {view !== 'tree' && meta ? (
            <div className="mt-1 text-[13px] text-muted-foreground">
              {meta.total} document{meta.total === 1 ? '' : 's'}
            </div>
          ) : (
            <div className="mt-1 text-[13px] text-muted-foreground">Workspace knowledge — specs, standards &amp; research.</div>
          )}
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
        <DocumentsListing slug={slug} view={view} onOpen={openDoc} onMeta={setMeta} />
      )}
    </div>
  );
}
