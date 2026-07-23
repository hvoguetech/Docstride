'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Plus, Folder as FolderIcon, FileText, X, Loader2, ChevronRight, ChevronDown } from 'lucide-react';

// Attach a whole folder to an issue (atlas #255). The folder's docs — including nested
// sub-folders — resolve live on the server, so docs added later appear automatically. Detach
// removes the folder as a unit. Sits alongside the individual "Documents" links in the sidebar.

type Doc = { id: string; title: string };
type AttachedFolder = { id: string; name: string; path: string; document_count: number; documents: Doc[] };
type RepoFolder = { id: string; name: string; path: string };

export function IssueFoldersSection({
  owner,
  repo,
  issueNumber,
}: {
  owner: string;
  repo: string;
  issueNumber: number;
}) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/folders`;
  const [folders, setFolders] = useState<AttachedFolder[]>([]);
  const [picking, setPicking] = useState(false);
  const [repoFolders, setRepoFolders] = useState<RepoFolder[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [error, setError] = useState<string | null>(null);

  const refresh = async () => {
    try { setFolders(await apiFetch<AttachedFolder[]>(base)); } catch { /* ignore */ }
  };
  useEffect(() => { refresh(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [owner, repo, issueNumber]);

  const openPicker = async () => {
    setPicking(true);
    setLoading(true);
    try {
      const data = await apiFetch<any>(`/repos/${owner}/${repo}/folders`);
      setRepoFolders(Array.isArray(data) ? data : data.folders || data.items || []);
    } catch { setRepoFolders([]); } finally { setLoading(false); }
  };

  const attach = async (fid: string) => {
    setBusyId(fid);
    setError(null);
    try {
      await apiFetch(`${base}/${fid}`, { method: 'POST' });
      setPicking(false);
      await refresh();
    } catch (e: any) {
      // Previously swallowed — a failed attach looked like "nothing happened". Surface it.
      setError(e?.message || 'Failed to attach folder');
    } finally {
      setBusyId(null);
    }
  };
  const detach = async (fid: string) => {
    setBusyId(fid);
    setError(null);
    try {
      await apiFetch(`${base}/${fid}`, { method: 'DELETE' });
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Failed to detach folder');
    } finally {
      setBusyId(null);
    }
  };

  const attachedIds = new Set(folders.map((f) => f.id));

  return (
    <div className="py-4 border-b">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Folders</h3>
        <button className="p-1 rounded hover:bg-muted transition-colors" onClick={openPicker} title="Attach a folder">
          <Plus className="h-3.5 w-3.5 text-muted-foreground" />
        </button>
      </div>

      {error && <p className="mb-2 text-xs text-red-600">{error}</p>}

      {picking && (
        <div className="mb-2 rounded border p-1">
          {loading ? (
            <p className="p-1 text-xs text-muted-foreground">Loading folders…</p>
          ) : repoFolders.length === 0 ? (
            <p className="p-1 text-xs text-muted-foreground">No folders in this repo</p>
          ) : (
            <div className="max-h-48 overflow-y-auto">
              {repoFolders.map((rf) => (
                <button
                  key={rf.id}
                  disabled={attachedIds.has(rf.id) || busyId === rf.id}
                  onClick={() => attach(rf.id)}
                  className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-accent disabled:opacity-40"
                >
                  <FolderIcon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <span className="truncate">{rf.path || rf.name}</span>
                  {attachedIds.has(rf.id) && <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">attached</span>}
                </button>
              ))}
            </div>
          )}
          <button className="mt-1 px-2 text-xs text-muted-foreground hover:text-foreground" onClick={() => setPicking(false)}>
            Close
          </button>
        </div>
      )}

      {folders.length > 0 ? (
        <div className="space-y-1">
          {folders.map((f) => (
            <div key={f.id}>
              <div className="flex items-center gap-2 group">
                <button
                  onClick={() => setExpanded((e) => ({ ...e, [f.id]: !e[f.id] }))}
                  className="flex min-w-0 flex-1 items-center gap-1.5 text-sm hover:text-primary"
                >
                  {expanded[f.id] ? <ChevronDown className="h-3.5 w-3.5 shrink-0" /> : <ChevronRight className="h-3.5 w-3.5 shrink-0" />}
                  <FolderIcon className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                  <span className="truncate">{f.name}</span>
                  <span className="shrink-0 rounded bg-muted px-1 text-[10px] text-muted-foreground">{f.document_count}</span>
                </button>
                <button
                  type="button"
                  title="Detach folder"
                  disabled={busyId === f.id}
                  className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-red-600 disabled:opacity-50"
                  onClick={() => detach(f.id)}
                >
                  {busyId === f.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                </button>
              </div>
              {expanded[f.id] && (
                <div className="ml-5 mt-1 space-y-0.5 border-l pl-2">
                  {f.documents.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No documents in this folder</p>
                  ) : (
                    f.documents.map((d) => (
                      <Link key={d.id} href={`/${owner}/${repo}/docs/${d.id}`} className="flex items-center gap-1.5 text-xs hover:text-primary">
                        <FileText className="h-3 w-3 shrink-0 text-muted-foreground" />
                        <span className="truncate">{d.title}</span>
                      </Link>
                    ))
                  )}
                </div>
              )}
            </div>
          ))}
        </div>
      ) : (
        !picking && <p className="text-sm text-muted-foreground">No folders attached</p>
      )}
    </div>
  );
}
