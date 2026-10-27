'use client';

/**
 * All Projects — the hub for every project (repository) and its management. This is the single
 * home for project actions: browse/search, create, and per-project actions (invite members,
 * manage team, dashboard, issues, settings) via each card's ⋮ menu. The Builder stays
 * intent-first and only *switches* the active project; it no longer lists or manages them.
 * Individual boards live at /{owner}/{repo}; the create flow is /repositories/new.
 *
 * Look: the Docstride "Ink & Teal" theme — cards (or a compact list) on the tinted canvas.
 * Accessibility (WCAG 2.2 AA): each project's name is a real link stretched over its card/row, so
 * the whole card is clickable and keyboard users get one tab stop with a visible focus ring; the
 * search has a label; the result count is announced politely; toggles expose aria-pressed.
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useApi } from '@/lib/use-api';
import { ROUTES } from '@/lib/routes';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ProjectActionsMenu } from '@/components/members/project-actions-menu';
import {
  Plus, Search, FolderOpen, Lock, Globe, Sparkles, AlertCircle, LayoutGrid, List, Github,
} from 'lucide-react';

interface Repo {
  id: string;
  name: string;
  description?: string | null;
  visibility?: string;
  workspace_id?: string | null;
  github_repo?: string | null;
  github_owner?: string | null;
  updated_at?: string;
  owner?: { username: string } | null;
}

type View = 'grid' | 'list';
const VIEW_KEY = 'projects-view';

/** Two-letter monogram for the tile: "demo-project" → "DP", "api" → "AP". */
function monogram(name: string) {
  const parts = name.split(/[\s._-]+/).filter(Boolean);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase();
}

/** "2h ago", "yesterday", "3 days ago", or a date. */
function relativeTime(iso?: string) {
  if (!iso) return '';
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return '';
  const mins = Math.round((Date.now() - then) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs}h ago`;
  const days = Math.round(hrs / 24);
  if (days === 1) return 'yesterday';
  if (days < 7) return `${days} days ago`;
  return new Date(iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function VisibilityPill({ visibility }: { visibility?: string }) {
  if (!visibility) return null;
  const isPublic = visibility === 'public';
  return (
    <span className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium text-muted-foreground">
      {isPublic ? <Globe aria-hidden className="h-3 w-3" /> : <Lock aria-hidden className="h-3 w-3" />}
      {isPublic ? 'Public' : 'Private'}
    </span>
  );
}

export default function AllProjectsPage() {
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
  const [view, setView] = useState<View>('grid');
  useEffect(() => {
    try {
      setSavedWs(window.localStorage.getItem('settings.workspaceSlug'));
      if (window.localStorage.getItem(VIEW_KEY) === 'list') setView('list');
    } catch { /* ignore */ }
  }, []);
  const chooseView = (v: View) => {
    setView(v);
    try { window.localStorage.setItem(VIEW_KEY, v); } catch { /* ignore */ }
  };
  const activeWs = savedWs || (wsData?.workspaces ?? [])[0]?.slug || null;

  const allRepos = (data?.repositories ?? []).filter((r) => r.owner?.username);
  const repos = (scoped && activeWs
    ? allRepos.filter((r) => r.workspace_id && slugById.get(r.workspace_id) === activeWs)
    : allRepos
  ).slice().sort((a, b) => (b.updated_at ?? '').localeCompare(a.updated_at ?? ''));
  const q = search.trim().toLowerCase();
  const filtered = q
    ? repos.filter((r) => r.name.toLowerCase().includes(q) || r.description?.toLowerCase().includes(q))
    : repos;

  const segBtn = (on: boolean) => cn(
    'inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-xs font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none',
    on ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
  );
  // One visible focus ring on the whole card/row when its (stretched) link has keyboard focus.
  const focusRing = 'has-[a:focus-visible]:ring-2 has-[a:focus-visible]:ring-ring has-[a:focus-visible]:ring-offset-2 has-[a:focus-visible]:ring-offset-canvas';

  return (
    <div className="w-full px-6 py-7 lg:px-8">
      {/* Page header */}
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          {activeWs && scoped && (
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{activeWs}</p>
          )}
          <h1 className="mt-1 text-[28px] font-bold leading-tight tracking-tight">Projects</h1>
          <p className="mt-1 text-sm text-muted-foreground">Open a project to work on its specs, files and issues.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button asChild variant="outline" className="bg-card">
            <Link href={ROUTES.builder}><Sparkles className="mr-1.5 h-4 w-4" aria-hidden /> Start from a spec</Link>
          </Button>
          <Button asChild>
            <Link href="/repositories/new"><Plus className="mr-1.5 h-4 w-4" aria-hidden /> New project</Link>
          </Button>
        </div>
      </header>

      {/* Toolbar: search · scope · count · view */}
      <div className="mt-6 flex flex-wrap items-center gap-3">
        <form role="search" onSubmit={(e) => e.preventDefault()} className="relative w-full sm:w-80">
          <label htmlFor="project-search" className="sr-only">Search projects</label>
          <Search aria-hidden className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            id="project-search"
            type="search"
            placeholder="Search projects…"
            autoComplete="off"
            className="h-9 rounded-lg border-foreground/45 bg-card pl-9 dark:border-foreground/40"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </form>

        {activeWs && (
          <div role="group" aria-label="Workspace" className="inline-flex items-center gap-0.5 rounded-lg border bg-muted p-0.5">
            <button type="button" aria-pressed={scoped} onClick={() => setScoped(true)} className={segBtn(scoped)}>This workspace</button>
            <button type="button" aria-pressed={!scoped} onClick={() => setScoped(false)} className={segBtn(!scoped)}>All workspaces</button>
          </div>
        )}

        <p aria-live="polite" className="text-sm text-muted-foreground sm:ml-auto">
          {!loading && !error && `${filtered.length} ${filtered.length === 1 ? 'project' : 'projects'}`}
        </p>
        <div role="group" aria-label="Layout" className="inline-flex items-center gap-0.5 rounded-lg border bg-muted p-0.5">
          <button type="button" aria-pressed={view === 'grid'} aria-label="Cards" title="Cards" onClick={() => chooseView('grid')} className={segBtn(view === 'grid')}>
            <LayoutGrid aria-hidden className="h-4 w-4" />
          </button>
          <button type="button" aria-pressed={view === 'list'} aria-label="List" title="List" onClick={() => chooseView('list')} className={segBtn(view === 'list')}>
            <List aria-hidden className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Loading: skeletons (announced once) */}
      {loading && (
        <div role="status" className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          <span className="sr-only">Loading projects…</span>
          {[0, 1, 2].map((i) => (
            <div key={i} aria-hidden className="rounded-[14px] border bg-card p-5 shadow-sm">
              <div className="flex items-center gap-3">
                <div className="h-[42px] w-[42px] animate-pulse rounded-[11px] bg-muted motion-reduce:animate-none" />
                <div className="flex-1 space-y-2">
                  <div className="h-3.5 w-2/3 animate-pulse rounded bg-muted motion-reduce:animate-none" />
                  <div className="h-3 w-1/3 animate-pulse rounded bg-muted motion-reduce:animate-none" />
                </div>
              </div>
              <div className="mt-4 h-3 w-full animate-pulse rounded bg-muted motion-reduce:animate-none" />
              <div className="mt-2 h-3 w-4/5 animate-pulse rounded bg-muted motion-reduce:animate-none" />
            </div>
          ))}
        </div>
      )}

      {error && !loading && (
        <div role="alert" className="mt-5 flex items-center gap-2 rounded-xl border border-destructive/40 bg-card p-4 text-sm">
          <AlertCircle aria-hidden className="h-4 w-4 shrink-0 text-destructive" />
          Couldn’t load your projects. Try again shortly.
        </div>
      )}

      {!loading && !error && filtered.length > 0 && view === 'grid' && (
        <ul role="list" className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {filtered.map((r) => {
            const owner = r.owner!.username;
            const ws = r.workspace_id ? slugById.get(r.workspace_id) : undefined;
            const linked = r.github_owner && r.github_repo ? `${r.github_owner}/${r.github_repo}` : null;
            return (
              <li
                key={r.id}
                className={cn(
                  'group relative flex flex-col gap-3 rounded-[14px] border bg-card p-[18px] shadow-sm',
                  'transition-[border-color,box-shadow] duration-150 hover:border-primary/60 hover:shadow-md motion-reduce:transition-none',
                  focusRing,
                )}
              >
                <div className="flex items-start gap-3">
                  <span aria-hidden className="grid h-[42px] w-[42px] shrink-0 place-items-center rounded-[11px] bg-accent text-sm font-bold text-accent-foreground">
                    {monogram(r.name)}
                  </span>
                  <div className="min-w-0 flex-1">
                    <h2 className="truncate text-[15px] font-semibold leading-6">
                      {/* Opening a project lands on its Documents. The link's ::after covers the card. */}
                      <Link
                        href={ROUTES.documentsProject(owner, r.name)}
                        className="outline-none after:absolute after:inset-0 after:rounded-[14px] after:content-[''] group-hover:text-primary"
                      >
                        {r.name}
                      </Link>
                    </h2>
                    <p className="truncate text-xs text-muted-foreground">{owner}</p>
                  </div>
                  <ProjectActionsMenu owner={owner} repo={r.name} repoId={r.id} workspaceSlug={ws} className="relative z-10 -mr-1.5 -mt-1" />
                </div>

                <p className={cn('line-clamp-2 min-h-10 text-sm text-muted-foreground', !r.description && 'italic')}>
                  {r.description || 'No description'}
                </p>

                {linked && (
                  <p className="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
                    <Github aria-hidden className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{linked}</span>
                  </p>
                )}

                <div className="mt-auto flex items-center gap-2 border-t pt-3 text-xs text-muted-foreground">
                  <VisibilityPill visibility={r.visibility} />
                  {r.updated_at && <span className="truncate">Updated {relativeTime(r.updated_at)}</span>}
                  {!scoped && ws && <span className="ml-auto truncate">{ws}</span>}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {!loading && !error && filtered.length > 0 && view === 'list' && (
        <ul role="list" className="mt-5 overflow-hidden rounded-[14px] border bg-card shadow-sm">
          {filtered.map((r) => {
            const owner = r.owner!.username;
            const ws = r.workspace_id ? slugById.get(r.workspace_id) : undefined;
            return (
              <li key={r.id} className={cn('group relative flex items-center gap-4 border-b px-4 py-3 last:border-b-0 hover:bg-muted/60', focusRing, 'has-[a:focus-visible]:ring-inset has-[a:focus-visible]:ring-offset-0')}>
                <span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-accent text-xs font-bold text-accent-foreground">{monogram(r.name)}</span>
                <div className="w-56 min-w-0 shrink-0">
                  <h2 className="truncate text-sm font-semibold">
                    <Link href={ROUTES.documentsProject(owner, r.name)} className="outline-none after:absolute after:inset-0 after:content-[''] group-hover:text-primary">
                      {r.name}
                    </Link>
                  </h2>
                  <p className="truncate text-xs text-muted-foreground">{owner}</p>
                </div>
                <p className="hidden min-w-0 flex-1 truncate text-sm text-muted-foreground md:block">{r.description || '—'}</p>
                <span className="hidden w-24 shrink-0 sm:block"><VisibilityPill visibility={r.visibility} /></span>
                <span className="hidden w-28 shrink-0 text-xs text-muted-foreground lg:block">{relativeTime(r.updated_at)}</span>
                {!scoped && <span className="hidden w-32 shrink-0 truncate text-xs text-muted-foreground xl:block">{ws}</span>}
                <ProjectActionsMenu owner={owner} repo={r.name} repoId={r.id} workspaceSlug={ws} className="relative z-10 ml-auto" />
              </li>
            );
          })}
        </ul>
      )}

      {!loading && !error && filtered.length === 0 && (
        <div className="mt-5 flex flex-col items-center justify-center rounded-[14px] border border-dashed bg-card/60 px-6 py-16 text-center">
          <div aria-hidden className="mb-4 grid h-12 w-12 place-items-center rounded-xl bg-accent text-accent-foreground">
            <FolderOpen className="h-6 w-6" />
          </div>
          <h2 className="text-base font-semibold">{q ? 'No matching projects' : 'No projects yet'}</h2>
          <p className="mt-1 max-w-sm text-sm text-muted-foreground">
            {q
              ? `Nothing matches “${search}”. ${scoped && activeWs ? 'Try another name, or show all workspaces.' : 'Try another name.'}`
              : 'Create your first project, or start from an idea in the Builder.'}
          </p>
          {!q && (
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              <Button asChild><Link href="/repositories/new"><Plus className="mr-1.5 h-4 w-4" aria-hidden /> New project</Link></Button>
              <Button asChild variant="outline" className="bg-card"><Link href={ROUTES.builder}><Sparkles className="mr-1.5 h-4 w-4" aria-hidden /> Start from a spec</Link></Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
