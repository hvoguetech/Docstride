'use client';
import { formatDate } from '@/lib/format-date';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from '@/components/app-link';
import { useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { ProjectActions } from './project-actions';
import { FavoriteStar } from '@/components/favorites/favorite-star';
import { findRepo, toggleRepoFavorite, useFavorites } from '@/lib/favorites';
import { openNewProject } from '@/lib/new-project-events';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { RepoPrimaryButton, RepoSearch, RepoTab, RepoEmpty } from '@/components/shell/repo-page';
import { Plus, FolderOpen, Lock, Globe, Layers, ChevronRight, User } from 'lucide-react';

interface Repository {
  id: string;
  owner_id: string;
  name: string;
  description: string | null;
  visibility: string;
  workspace_id?: string | null;   // null: a personal project, only its owner can open it
  identifier?: string | null;     // issue-ID prefix (DP in DP-9)
  created_at: string;
  updated_at: string;
  owner?: { username: string; email: string };
}

interface RepoListResponse {
  repositories: Repository[];
  total: number;
  skip: number;
  limit: number;
}

type Scope = 'all' | 'public' | 'private';

export default function ProjectsPage() {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const [scope, setScope] = useState<Scope>('all');
  const { data, loading, error, refetch } = useApi<RepoListResponse>('/repos');
  const { user } = useCurrentUser();

  const all = data?.repositories ?? [];
  const isPublic = (r: Repository) => r.visibility === 'public';
  const counts = { all: all.length, public: all.filter(isPublic).length, private: all.filter((r) => !isPublic(r)).length };
  const needle = search.trim().toLowerCase();
  const filteredRepos = all.filter((r) => {
    if (scope === 'public' && !isPublic(r)) return false;
    if (scope === 'private' && isPublic(r)) return false;
    return !needle || r.name.toLowerCase().includes(needle) || (r.description ?? '').toLowerCase().includes(needle)
      || (r.owner?.username ?? '').toLowerCase().includes(needle);
  });
  const repoHref = (r: Repository) => `/${r.owner?.username}/${r.name}/issues`;
  const favs = useFavorites();

  return (
    // Edge to edge, like the Issues list: the headline, the search, the tabs, then the projects.
    <div className="flex min-h-full flex-col bg-card">
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <FolderOpen aria-hidden className="h-[18px] w-[18px] text-primary" />
          Projects
        </h1>
        <div className="ml-auto flex items-center gap-2.5">
          <RepoPrimaryButton onClick={openNewProject}>New project</RepoPrimaryButton>
        </div>
      </header>

      <div className="flex shrink-0 flex-wrap items-center gap-2 px-4 pb-2.5 pt-3">
        <RepoSearch value={search} onChange={setSearch} placeholder="Search projects" />
      </div>

      <div role="group" aria-label="Show projects" className="flex h-[42px] shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-border px-3">
        <RepoTab active={scope === 'all'} onClick={() => setScope('all')} icon={Layers} label="All" count={loading ? null : counts.all} />
        <RepoTab active={scope === 'public'} onClick={() => setScope('public')} icon={Globe} label="Public" count={loading ? null : counts.public} />
        <RepoTab active={scope === 'private'} onClick={() => setScope('private')} icon={Lock} label="Private" count={loading ? null : counts.private} />
      </div>

      <div className="flex-1 px-4 pb-6 pt-3">
        {error && (
          <p role="alert" className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
            Failed to load projects: {error}
          </p>
        )}

        {loading ? (
          <div className="overflow-hidden rounded-xl border border-border">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-[62px] w-full rounded-none border-t border-border/70 first:border-t-0" />
            ))}
          </div>
        ) : error ? null : filteredRepos.length === 0 ? (
          <RepoEmpty
            icon={FolderOpen}
            title={all.length === 0 ? 'No projects yet' : 'No projects found'}
            action={all.length === 0 && (
              <Button onClick={openNewProject}>
                <Plus className="mr-2 h-4 w-4" />
                Create a project
              </Button>
            )}
          >
            {all.length === 0 ? 'Create your first project to get started.' : 'Try another search or tab.'}
          </RepoEmpty>
        ) : (
          <div>
            <div className="overflow-hidden rounded-xl border border-border">
              {filteredRepos.map((repo) => (
                <div
                  key={repo.id}
                  onClick={() => router.push(repoHref(repo))}
                  className="group flex cursor-pointer items-center gap-3.5 border-t border-border/70 px-3 py-2.5 transition-colors first:border-t-0 hover:bg-primary/[0.04]"
                >
                  <FolderOpen aria-hidden className="h-[18px] w-[18px] shrink-0 text-muted-foreground" />
                  <div className="min-w-0 flex-1">
                    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
                      <Link
                        href={repoHref(repo)}
                        onClick={(e) => e.stopPropagation()}
                        className="min-w-0 truncate rounded-sm text-[14px] font-semibold leading-snug text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        <span className="font-normal text-muted-foreground">{repo.owner?.username}/</span>{repo.name}
                      </Link>
                      {repo.owner?.username && (
                        <FavoriteStar
                          active={!!(favs && findRepo(repo.owner.username, repo.name))}
                          onToggle={() => toggleRepoFavorite(repo.owner!.username, repo.name)}
                          what={repo.name}
                          className={cn('h-6 w-6 shrink-0', !(favs && findRepo(repo.owner.username, repo.name)) && 'opacity-50 hover:opacity-100')}
                          size="h-[15px] w-[15px]"
                        />
                      )}
                      <span
                        className={cn(
                          'inline-flex h-[19px] shrink-0 items-center gap-1 rounded-full border px-2 text-[11px] font-semibold leading-none',
                          isPublic(repo)
                            ? 'border-primary/30 bg-primary/10 text-primary'
                            : 'border-border bg-foreground/[0.04] text-foreground/75',
                        )}
                      >
                        {isPublic(repo) ? <Globe aria-hidden className="h-3 w-3" /> : <Lock aria-hidden className="h-3 w-3" />}
                        {isPublic(repo) ? 'Public' : 'Private'}
                      </span>
                      {repo.workspace_id === null && (
                        <span
                          title="Only its owner can open it. Use Move to workspace in the ⋯ menu to share it with the workspace."
                          className="inline-flex h-[19px] shrink-0 items-center gap-1 rounded-full border border-amber-300/70 bg-amber-50 px-2 text-[11px] font-semibold leading-none text-amber-800 dark:border-amber-800/70 dark:bg-amber-950/40 dark:text-amber-300"
                        >
                          <User aria-hidden className="h-3 w-3" />
                          Personal
                        </span>
                      )}
                    </div>
                    {repo.description && (
                      <p className="mt-0.5 truncate text-[12.5px] text-muted-foreground">{repo.description}</p>
                    )}
                  </div>
                  <span className="hidden w-[120px] shrink-0 text-right text-[12.5px] text-muted-foreground sm:block">
                    {formatDate(repo.updated_at)}
                  </span>
                  {/* Edit / Delete — your own projects only (the API refuses anyone else). */}
                  {user && repo.owner_id === user.id && repo.owner?.username ? (
                    <ProjectActions
                      project={{ id: repo.id, name: repo.name, description: repo.description, owner: repo.owner.username, workspaceId: repo.workspace_id ?? null, identifier: repo.identifier ?? null }}
                      onChanged={refetch}
                    />
                  ) : (
                    <ChevronRight aria-hidden className="mx-1.5 h-4 w-4 shrink-0 text-muted-foreground/60 transition-colors group-hover:text-foreground" />
                  )}
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
