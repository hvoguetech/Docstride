'use client';
import { formatDate, formatDateTime } from '@/lib/format-date';

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Progress } from '@/components/ui/progress';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Plus,
  Search,
  Kanban,
  Calendar,
  Users,
  MoreHorizontal,
  Clock,
  CheckCircle2
} from 'lucide-react';
import Link from 'next/link';

// Matches the backend ProjectResponse schema (note: field is `name`, not `title`).
interface ApiProject {
  id: string;
  name: string;
  description: string | null;
  state: string;
  repository_id?: string | null;
  workspace_id?: string | null;
  created_at: string;
  updated_at: string;
  columns?: any[];
}

interface ProjectsResponse {
  projects: ApiProject[];
  total: number;
}

interface ApiRepo {
  id: string;
  name: string;
  owner?: { username: string } | null;
}

interface ReposResponse {
  repositories: ApiRepo[];
  total: number;
}

// Mock projects data (fallback)
const mockProjects = [
  {
    id: '1',
    title: 'Q1 2024 Planning',
    description: 'Planning and tracking for Q1 2024 objectives and key results',
    state: 'open',
    owner: {
      username: 'alice',
      avatarUrl: null
    },
    collaborators: [
      { username: 'alice', avatarUrl: null },
      { username: 'bob', avatarUrl: null },
      { username: 'charlie', avatarUrl: null }
    ],
    stats: {
      totalCards: 24,
      completedCards: 16,
      columns: 4
    },
    updatedAt: '2024-01-20T14:30:00Z',
    createdAt: '2024-01-10T09:00:00Z'
  },
  {
    id: '2',
    title: 'Bug Triage Board',
    description: 'Track and prioritize bugs across all repositories',
    state: 'open',
    owner: {
      username: 'alice',
      avatarUrl: null
    },
    collaborators: [
      { username: 'alice', avatarUrl: null },
      { username: 'dev-team', avatarUrl: null }
    ],
    stats: {
      totalCards: 18,
      completedCards: 12,
      columns: 5
    },
    updatedAt: '2024-01-19T16:45:00Z',
    createdAt: '2024-01-05T14:20:00Z'
  },
  {
    id: '3',
    title: 'Feature Development Pipeline',
    description: 'Track new feature development from idea to deployment',
    state: 'open',
    owner: {
      username: 'alice',
      avatarUrl: null
    },
    collaborators: [
      { username: 'alice', avatarUrl: null },
      { username: 'product-team', avatarUrl: null }
    ],
    stats: {
      totalCards: 35,
      completedCards: 28,
      columns: 6
    },
    updatedAt: '2024-01-18T11:20:00Z',
    createdAt: '2024-01-01T10:00:00Z'
  }
];

interface MappedProject {
  id: string;
  title: string;
  description: string;
  state: string;
  owner: { username: string; avatarUrl: null };
  // Repo this project lives in (used to build the project link).
  repoOwner: string;
  repoName: string;
  collaborators: { username: string; avatarUrl: null }[];
  stats: { totalCards: number; completedCards: number; columns: number };
  updatedAt: string;
  createdAt: string;
}

function mapApiProject(p: ApiProject, repo: ApiRepo): MappedProject {
  // Count cards from columns if available
  const columns = p.columns || [];
  const totalCards = columns.reduce((sum: number, col: any) => sum + (col.cards?.length || 0), 0);
  // Estimate completed cards from last column (typically "Done")
  const lastCol = columns.length > 0 ? columns[columns.length - 1] : null;
  const completedCards = lastCol?.cards?.length || 0;

  const repoOwner = repo.owner?.username || 'unknown';

  return {
    id: p.id,
    title: p.name,
    description: p.description || '',
    state: p.state || 'open',
    owner: {
      username: repoOwner,
      avatarUrl: null
    },
    repoOwner,
    repoName: repo.name,
    collaborators: [],
    stats: {
      totalCards,
      completedCards,
      columns: columns.length
    },
    updatedAt: p.updated_at,
    createdAt: p.created_at
  };
}

export default function ProjectsPage() {
  // There is no cross-repo "all projects" endpoint, so resolve the user's repos via
  // GET /repos (returns the current user's repositories) and aggregate the projects
  // from each repo. This de-hardcodes the previous alice/demo-project assumption.
  const [projects, setProjects] = useState<MappedProject[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError(null);
      try {
        const reposRes = await apiFetch<ReposResponse>('/repos');
        const repos = reposRes.repositories || [];
        const results = await Promise.all(
          repos.map(async (repo) => {
            const owner = repo.owner?.username;
            if (!owner) return [] as MappedProject[];
            try {
              const data = await apiFetch<ProjectsResponse>(`/repos/${owner}/${repo.name}/projects`);
              return (data.projects || []).map((p) => mapApiProject(p, repo));
            } catch {
              return [] as MappedProject[];
            }
          })
        );
        if (!cancelled) {
          setProjects(
            results
              .flat()
              .sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1))
          );
        }
      } catch (err: any) {
        if (!cancelled) setError(err.message || 'Failed to load projects');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const breadcrumbs = [
    { title: 'Projects', isCurrentPage: true }
  ];

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      {/* Breadcrumb */}
      <Breadcrumb items={breadcrumbs} />

      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Projects</h1>
          <p className="text-muted-foreground">
            Organize your work with project boards
          </p>
        </div>
        <Button asChild>
          <Link href="/projects/new">
            <Plus className="h-4 w-4 mr-2" />
            New Project
          </Link>
        </Button>
      </div>

      {/* Search and Filters */}
      <div className="flex items-center space-x-4">
        <div className="relative flex-1 max-w-sm">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-muted-foreground h-4 w-4" />
          <Input
            placeholder="Search projects..."
            className="pl-9"
          />
        </div>
        <div className="flex items-center space-x-2">
          <Button variant="outline" size="sm">State</Button>
          <Button variant="outline" size="sm">Owner</Button>
          <Button variant="outline" size="sm">Sort</Button>
        </div>
      </div>

      {/* Loading state */}
      {loading && (
        <div className="container mx-auto px-4 py-8 space-y-6">
          {/* Header skeleton: title + primary action button */}
          <div className="flex items-center justify-between">
            <Skeleton className="h-8 w-40" />
            <Skeleton className="h-9 w-32" />
          </div>
          {/* Card skeletons in the same grid the loaded list uses */}
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-28" />
            ))}
          </div>
        </div>
      )}

      {/* Error banner (non-blocking, mock data shown) */}
      {error && !loading && (
        <div className="rounded-md bg-yellow-50 p-3">
          <p className="text-sm text-yellow-700">
            Could not load projects. {error}
          </p>
        </div>
      )}

      {/* Projects Grid */}
      {!loading && (
        <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
          {projects.map((project) => {
            const progress = project.stats.totalCards > 0
              ? Math.round((project.stats.completedCards / project.stats.totalCards) * 100)
              : 0;

            return (
              <Card key={project.id} className="hover:shadow-lg transition-shadow cursor-pointer" asChild>
                <Link href={`/projects/${project.id}?owner=${encodeURIComponent(project.repoOwner)}&repo=${encodeURIComponent(project.repoName)}`}>
                  <CardHeader>
                    <div className="flex items-start justify-between">
                      <div className="space-y-2 flex-1">
                        <div className="flex items-center space-x-2">
                          <Kanban className="h-5 w-5 text-muted-foreground" />
                          <CardTitle className="text-lg">{project.title}</CardTitle>
                          <Badge variant={project.state === 'open' ? 'default' : 'secondary'}>
                            {project.state}
                          </Badge>
                        </div>
                        <CardDescription className="line-clamp-2">
                          {project.description}
                        </CardDescription>
                      </div>
                      <Button variant="ghost" size="sm" className="h-8 w-8 p-0">
                        <MoreHorizontal className="h-4 w-4" />
                      </Button>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-4">
                    {/* Progress */}
                    <div className="space-y-2">
                      <div className="flex items-center justify-between text-sm">
                        <span>Progress</span>
                        <span className="font-medium">{progress}%</span>
                      </div>
                      <Progress value={progress} className="h-2" />
                      <div className="flex items-center justify-between text-xs text-muted-foreground">
                        <span>{project.stats.completedCards} completed</span>
                        <span>{project.stats.totalCards} total cards</span>
                      </div>
                    </div>

                    {/* Stats */}
                    <div className="flex items-center justify-between text-sm text-muted-foreground">
                      <div className="flex items-center space-x-4">
                        <div className="flex items-center space-x-1">
                          <Kanban className="h-4 w-4" />
                          <span>{project.stats.columns} columns</span>
                        </div>
                        <div className="flex items-center space-x-1">
                          <Users className="h-4 w-4" />
                          <span>{project.collaborators.length}</span>
                        </div>
                      </div>
                      <div className="flex items-center space-x-1">
                        <Clock className="h-4 w-4" />
                        <span>Updated {formatDate(project.updatedAt)}</span>
                      </div>
                    </div>

                    {/* Collaborators */}
                    <div className="flex items-center justify-between">
                      <div className="flex items-center space-x-2">
                        <span className="text-sm text-muted-foreground">Owner:</span>
                        <div className="flex items-center space-x-1">
                          <Avatar className="h-5 w-5">
                            <AvatarFallback className="text-xs">
                              {project.owner.username.charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                          <span className="text-sm font-medium">{project.owner.username}</span>
                        </div>
                      </div>
                      {project.collaborators.length > 0 && (
                        <div className="flex -space-x-1">
                          {project.collaborators.slice(0, 3).map((collaborator, index) => (
                            <Avatar key={index} className="h-6 w-6 border-2 border-background">
                              <AvatarFallback className="text-xs">
                                {collaborator.username.charAt(0).toUpperCase()}
                              </AvatarFallback>
                            </Avatar>
                          ))}
                          {project.collaborators.length > 3 && (
                            <div className="h-6 w-6 rounded-full bg-muted border-2 border-background flex items-center justify-center">
                              <span className="text-xs font-medium">
                                +{project.collaborators.length - 3}
                              </span>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </CardContent>
                </Link>
              </Card>
            );
          })}
        </div>
      )}

      {/* Empty State */}
      {!loading && projects.length === 0 && (
        <Card className="text-center py-12">
          <CardContent className="space-y-4">
            <Kanban className="h-12 w-12 text-muted-foreground mx-auto" />
            <div>
              <h3 className="text-lg font-semibold">No projects yet</h3>
              <p className="text-muted-foreground">
                Create your first project to start organizing your work
              </p>
            </div>
            <Button asChild>
              <Link href="/projects/new">
                <Plus className="h-4 w-4 mr-2" />
                Create Project
              </Link>
            </Button>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
