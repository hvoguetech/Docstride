'use client';

/**
 * Import-a-GitHub-repo dialog for the Builder (atlas #309). Lists the repos the workspace's GitHub
 * App can see (GET /workspaces/{slug}/github/repos), and imports the picked one as a project linked
 * to that GitHub repo (POST /repos accepts github_owner/github_repo/github_url). On success the
 * caller binds it as the active Builder project. Fail-open: no workspace / no integration shows a
 * short note + a link to the full New-project page.
 */

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Github, Search, Loader2, Lock, Globe, Check } from 'lucide-react';

interface GhRepo {
  id: number; full_name: string; owner: string; name: string;
  private: boolean; description?: string | null; language?: string | null; html_url?: string | null;
  default_branch?: string | null;
}

function sanitizeName(s: string): string {
  return s.replace(/[^a-zA-Z0-9_-]+/g, '-').replace(/^-+|-+$/g, '') || 'project';
}

export function ImportRepoDialog({
  open, onOpenChange, username, onImported, onScanSelected, scanSelectedUrls,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  username: string;
  onImported: (info: { owner: string; repo: string; branch?: string | null }) => void;
  // SCAN mode (atlas #501/#502): when provided, picking a repo does NOT create a project — it TOGGLES
  // the repo in the caller's scan set (grounding sources). The dialog stays open for multi-select.
  onScanSelected?: (info: { owner: string; repo: string; github_url: string; branch: string | null }) => void;
  scanSelectedUrls?: string[];  // github_urls already attached — rendered with a check
}) {
  const scanMode = Boolean(onScanSelected);
  const selectedSet = new Set(scanSelectedUrls || []);
  const [wsId, setWsId] = useState<string | null>(null);
  const [repos, setRepos] = useState<GhRepo[]>([]);
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [search, setSearch] = useState('');
  const [importing, setImporting] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Resolve the workspace + list its GitHub repos, only once the dialog opens.
  useEffect(() => {
    if (!open || loaded) return;
    let cancelled = false;
    setLoading(true);
    (async () => {
      try {
        const res = await apiFetch<{ workspaces: { id: string; slug: string; owner_id: string }[] }>('/workspaces');
        const arr = Array.isArray(res?.workspaces) ? res.workspaces : [];
        // Prefer the workspace the Builder is currently working in (its GitHub App is the relevant one).
        const saved = typeof window !== 'undefined' ? localStorage.getItem('settings.workspaceSlug') : null;
        const ws = arr.find((w) => w.slug === saved) || arr[0];
        if (!ws || cancelled) return;
        setWsId(ws.id);
        const list = await apiFetch<GhRepo[]>(
          `/workspaces/${encodeURIComponent(ws.slug)}/github/repos`).catch(() => [] as GhRepo[]);
        if (!cancelled) setRepos(Array.isArray(list) ? list : []);
      } catch { /* no workspace / not permitted */ }
      finally { if (!cancelled) { setLoading(false); setLoaded(true); } }
    })();
    return () => { cancelled = true; };
  }, [open, loaded, username]);

  const filtered = search.trim()
    ? repos.filter((r) => r.full_name.toLowerCase().includes(search.trim().toLowerCase()))
    : repos;

  const importRepo = async (r: GhRepo) => {
    if (importing != null) return;
    // SCAN mode: don't create a project — TOGGLE the repo in the caller's scan set. Stay open so the
    // user can attach several (atlas #502).
    if (scanMode) {
      onScanSelected!({ owner: r.owner, repo: r.name, github_url: r.html_url || '', branch: r.default_branch ?? null });
      return;
    }
    setImporting(r.id); setError(null);
    try {
      const body: Record<string, unknown> = {
        name: sanitizeName(r.name),
        description: r.description || '',
        visibility: r.private ? 'private' : 'public',
        github_owner: r.owner,
        github_repo: r.name,
      };
      if (r.html_url) body.github_url = r.html_url;
      if (wsId) body.workspace_id = wsId;
      const result = await apiFetch<{ name: string; github_default_branch?: string | null }>(
        '/repos', { method: 'POST', body: JSON.stringify(body) });
      // Surface the repo's branch in the Builder (the imported repo's default branch — prefer the
      // value the server persisted, else the one GitHub reported for the picked repo).
      onImported({ owner: username, repo: result.name, branch: result.github_default_branch ?? r.default_branch ?? null });
    } catch (e: any) {
      setError(e?.message || `Couldn't import ${r.full_name}`);
    } finally { setImporting(null); }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-1.5 text-base">
            <Github className="h-4 w-4" /> {scanMode ? 'Attach a repo to scan' : 'Import a repo from GitHub'}
          </DialogTitle>
        </DialogHeader>

        {loading ? (
          <div className="flex items-center gap-2 py-6 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading your repositories…
          </div>
        ) : repos.length === 0 ? (
          <div className="space-y-3 py-4 text-sm text-muted-foreground">
            <p>No GitHub repositories available — your workspace may not have the GitHub App connected yet.</p>
            <Button asChild variant="outline" size="sm">
              <Link href="/repositories/new">Create a project instead</Link>
            </Button>
          </div>
        ) : (
          <div className="space-y-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2 top-2.5 h-4 w-4 text-muted-foreground" />
              <Input value={search} onChange={(e) => setSearch(e.target.value)}
                     placeholder="Search your GitHub repositories…" className="pl-8" />
            </div>
            <div className="max-h-72 divide-y divide-border overflow-auto rounded-md border border-border">
              {filtered.length === 0 ? (
                <div className="px-2 py-3 text-sm text-muted-foreground">No repositories match.</div>
              ) : filtered.slice(0, 200).map((r) => {
                const checked = scanMode && selectedSet.has(r.html_url || '');
                return (
                <button
                  key={r.id}
                  type="button"
                  disabled={importing != null}
                  onClick={() => importRepo(r)}
                  className={`flex w-full items-center gap-2 px-2 py-2 text-left text-sm hover:bg-muted disabled:opacity-60${checked ? ' bg-muted/60' : ''}`}
                >
                  {importing === r.id
                    ? <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                    : checked
                      ? <Check className="h-3.5 w-3.5 shrink-0 text-[hsl(var(--copper))]" />
                      : <Github className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                  <span className="min-w-0 flex-1 truncate">{r.full_name}</span>
                  {r.language && <span className="shrink-0 text-[11px] text-muted-foreground">{r.language}</span>}
                  {r.private
                    ? <Lock className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                    : <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                </button>
                );
              })}
            </div>
            {error && <p className="text-xs text-destructive">{error}</p>}
            <p className="text-xs text-muted-foreground">
              {scanMode
                ? 'Pick one or more repos — the agent clones + reads them (read-only) to ground your spec. No project is created.'
                : 'Importing creates a project linked to the repo, then opens it here to spec.'}
            </p>
            {scanMode && (
              <div className="flex justify-end pt-1">
                <Button size="sm" onClick={() => onOpenChange(false)}>
                  Done{selectedSet.size ? ` (${selectedSet.size})` : ''}
                </Button>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
