'use client';

/**
 * All Projects — the hub for every project (repository) and its management. This is the single
 * home for project actions: browse/search, create, and per-project actions (invite members,
 * manage team, dashboard, issues, settings) via each card's ⋮ menu. The Builder stays
 * intent-first and only *switches* the active project; it no longer lists or manages them.
 * Individual boards live at /{owner}/{repo}; the create flow is /repositories/new.
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { ROUTES } from '@/lib/routes';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { ProjectActionsMenu } from '@/components/members/project-actions-menu';
import { Plus, Search, FolderOpen, Lock, Globe, Loader2, Sparkles } from 'lucide-react';

interface Repo {
  id: string;
  name: string;
  description?: string | null;
  visibility?: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
}

export default function AllProjectsPage() {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const { data, loading, error } = useApi<{ repositories: Repo[] }>('/repos');
  // Workspace slugs power the ⋮ "Invite member" / "Manage members" actions (best-effort).
  const { data: wsData } = useApi<{ workspaces: { id: string; slug: string }[] }>('/workspaces');
  const slugById = useMemo(
    () => new Map((wsData?.workspaces ?? []).map((w) => [w.id, w.slug])),
    [wsData],
  );

  // Scope to the active workspace (shared 'settings.workspaceSlug' with the rail/Builder); a toggle
  // reveals projects across every workspace.
  const [scoped, setScoped] = useState(true);
  const [savedWs, setSavedWs] = useState<string | null>(null);
  useEffect(() => {
    try { setSavedWs(window.localStorage.getItem('settings.workspaceSlug')); } catch { /* ignore */ }
  }, []);
  const activeWs = savedWs || (wsData?.workspaces ?? [])[0]?.slug || null;

  const allRepos = (data?.repositories ?? []).filter((r) => r.owner?.username);
  const repos = scoped && activeWs
    ? allRepos.filter((r) => r.workspace_id && slugById.get(r.workspace_id) === activeWs)
    : allRepos;
  const q = search.trim().toLowerCase();
  const filtered = q
    ? repos.filter((r) => r.name.toLowerCase().includes(q) || r.description?.toLowerCase().includes(q))
    : repos;

  return (
    <div className="container mx-auto max-w-5xl space-y-6 px-4 py-8">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Projects</h1>
          <p className="text-sm text-muted-foreground">
            {scoped && activeWs
              ? <>In workspace <span className="font-medium text-foreground">{activeWs}</span>. </>
              : <>Across all your workspaces. </>}
            {(activeWs || !scoped) && (
              <button
                type="button"
                onClick={() => setScoped((s) => !s)}
                className="font-medium text-primary hover:underline"
              >
                {scoped ? 'Show all workspaces' : `Scope to ${activeWs ?? 'workspace'}`}
              </button>
            )}
          </p>
        </div>
        <Button asChild>
          <Link href="/repositories/new"><Plus className="mr-1.5 h-4 w-4" /> New project</Link>
        </Button>
      </div>

      <div className="relative max-w-sm">
        <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          placeholder="Search projects…"
          className="pl-9"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {loading && (
        <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      )}

      {error && !loading && (
        <div className="rounded-md border border-destructive/30 bg-destructive/5 p-4 text-sm text-destructive">
          Couldn’t load your projects. Try again shortly.
        </div>
      )}

      {!loading && !error && (
        filtered.length > 0 ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {filtered.map((r) => {
              const key = `${r.owner!.username}/${r.name}`;
              return (
                <div
                  key={r.id}
                  // Opening a project lands on its Specs page in the Documents section.
                  onClick={() => router.push(ROUTES.documentsProject(r.owner!.username, r.name))}
                  className="group flex cursor-pointer items-start gap-3 rounded-xl border bg-card p-4 transition-shadow hover:shadow-md"
                >
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-sm font-semibold text-primary">
                    {r.name.charAt(0).toUpperCase()}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-semibold group-hover:text-primary">{key}</span>
                      {r.visibility && (
                        <Badge variant={r.visibility === 'public' ? 'default' : 'secondary'} className="shrink-0">
                          {r.visibility === 'public'
                            ? <><Globe className="mr-1 h-3 w-3" />Public</>
                            : <><Lock className="mr-1 h-3 w-3" />Private</>}
                        </Badge>
                      )}
                    </div>
                    {r.description && <p className="mt-0.5 truncate text-sm text-muted-foreground">{r.description}</p>}
                  </div>
                  <ProjectActionsMenu
                    owner={r.owner!.username}
                    repo={r.name}
                    repoId={r.id}
                    workspaceSlug={r.workspace_id ? slugById.get(r.workspace_id) : undefined}
                    className="opacity-60 hover:opacity-100 data-[state=open]:opacity-100"
                  />
                </div>
              );
            })}
          </div>
        ) : (
          <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed py-16 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary">
              <FolderOpen className="h-6 w-6" />
            </div>
            <h3 className="text-base font-semibold">{q ? 'No matching projects' : 'No projects yet'}</h3>
            <p className="mt-1 max-w-xs text-sm text-muted-foreground">
              {q ? `Nothing matches “${search}”.` : 'Create your first project, or start from an idea in the Builder.'}
            </p>
            {!q && (
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                <Button asChild><Link href="/repositories/new"><Plus className="mr-1.5 h-4 w-4" /> New project</Link></Button>
                <Button asChild variant="outline"><Link href="/builder"><Sparkles className="mr-1.5 h-4 w-4" /> Start from a spec</Link></Button>
              </div>
            )}
          </div>
        )
      )}
    </div>
  );
}
