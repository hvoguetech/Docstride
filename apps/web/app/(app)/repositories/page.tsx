'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useApi, apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Plus, Search, FolderOpen, Lock, Globe, GitBranch, Loader2 } from 'lucide-react';
import Link from 'next/link';
import { ProjectActionsMenu } from '@/components/members/project-actions-menu';

interface Repository {
  id: string;
  owner_id: string;
  name: string;
  description: string | null;
  visibility: string;
  created_at: string;
  updated_at: string;
  workspace_id?: string | null;
  owner?: { username: string; email: string };
}

interface RepoListResponse {
  repositories: Repository[];
  total: number;
  skip: number;
  limit: number;
}

interface WorkspaceLite {
  id: string;
  slug: string;
}

export default function ProjectsPage() {
  const router = useRouter();
  const [search, setSearch] = useState('');
  const { data, loading, error } = useApi<RepoListResponse>('/repos');
  // Map workspace_id → slug so a project card can offer member actions scoped to its workspace
  // (the repo list carries only workspace_id; the team/invite surfaces are keyed by slug).
  const { data: wsData } = useApi<{ workspaces: WorkspaceLite[] }>('/workspaces');
  const slugById = new Map((wsData?.workspaces ?? []).map((w) => [w.id, w.slug]));

  const filteredRepos = data?.repositories?.filter(
    (r) =>
      !search ||
      r.name.toLowerCase().includes(search.toLowerCase()) ||
      r.description?.toLowerCase().includes(search.toLowerCase())
  ) || [];

  const breadcrumbs = [{ title: 'Projects', isCurrentPage: true }];

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      <Breadcrumb items={breadcrumbs} />

      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Projects</h1>
          <p className="text-muted-foreground">
            Manage your projects and collaborate with others
          </p>
        </div>
        <Button asChild>
          <Link href="/repositories/new">
            <Plus className="h-4 w-4 mr-2" />
            New Project
          </Link>
        </Button>
      </div>

      <div className="flex items-center space-x-4">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-muted-foreground h-4 w-4" />
          <Input
            placeholder="Search projects..."
            className="pl-9"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
      </div>

      {loading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      )}

      {error && (
        <div className="rounded-md bg-red-50 p-4">
          <p className="text-sm text-red-700">Failed to load projects: {error}</p>
          <p className="text-xs text-red-500 mt-1">Make sure the backend is running on port 4000</p>
        </div>
      )}

      {!loading && !error && (
        <div className="space-y-4">
          {filteredRepos.map((repo) => (
            <div
              key={repo.id}
              onClick={() => router.push(`/${repo.owner?.username}/${repo.name}/issues`)}
              className="cursor-pointer"
            >
            <Card className="hover:shadow-md transition-shadow">
              <CardHeader>
                <div className="flex items-start justify-between">
                  <div className="space-y-2">
                    <div className="flex items-center space-x-2">
                      <FolderOpen className="h-5 w-5 text-muted-foreground" />
                      <span className="text-xl font-semibold text-primary hover:underline">
                        {repo.owner?.username}/{repo.name}
                      </span>
                      <Badge variant={repo.visibility === 'public' ? 'default' : 'secondary'}>
                        {repo.visibility === 'public' ? (
                          <><Globe className="h-3 w-3 mr-1" />Public</>
                        ) : (
                          <><Lock className="h-3 w-3 mr-1" />Private</>
                        )}
                      </Badge>
                    </div>
                    {repo.description && (
                      <p className="text-muted-foreground">{repo.description}</p>
                    )}
                  </div>
                  <ProjectActionsMenu
                    owner={repo.owner?.username || ''}
                    repo={repo.name}
                    repoId={repo.id}
                    workspaceSlug={repo.workspace_id ? slugById.get(repo.workspace_id) : undefined}
                  />
                </div>
              </CardHeader>
              <CardContent>
                <div className="flex items-center justify-between">
                  <div className="flex items-center space-x-6">
                    <span className="flex items-center space-x-1 text-sm text-muted-foreground">
                      <GitBranch className="h-4 w-4" />
                      <span>Issues</span>
                    </span>
                  </div>
                  <div className="text-sm text-muted-foreground">
                    Updated {formatDate(repo.updated_at)}
                  </div>
                </div>
              </CardContent>
            </Card>
            </div>
          ))}

          {filteredRepos.length === 0 && !loading && (
            <Card className="text-center py-12">
              <CardContent className="space-y-4">
                <FolderOpen className="h-12 w-12 text-muted-foreground mx-auto" />
                <div>
                  <h3 className="text-lg font-semibold">
                    {search ? 'No matching projects' : 'No projects yet'}
                  </h3>
                  <p className="text-muted-foreground">
                    {search ? 'Try a different search term' : 'Create your first project to get started'}
                  </p>
                </div>
                {!search && (
                  <Button asChild>
                    <Link href="/repositories/new">
                      <Plus className="h-4 w-4 mr-2" />
                      Create Project
                    </Link>
                  </Button>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
