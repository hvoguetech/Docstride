'use client';

import { useEffect, useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { KanbanBoard } from './kanban-board';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Loader2 } from 'lucide-react';

interface ApiCard {
  id: string;
  position: number;
  issue_id?: string | null;
  note?: string | null;
  issue?: {
    number: number;
    title: string;
    labels?: { name: string; color: string }[];
    assignees?: { username: string; avatar_url?: string | null }[];
    repository?: { owner: string; name: string };
  } | null;
}

interface ApiColumn {
  id: string;
  name: string;
  position: number;
  cards?: ApiCard[];
}

// Matches the backend ProjectResponse schema (field is `name`, not `title`).
interface ApiProject {
  id: string;
  name: string;
  description: string | null;
  state: string;
  repository_id?: string | null;
  columns?: ApiColumn[];
  created_at: string;
  updated_at: string;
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

// Mock project data (fallback)
const mockProject = {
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
  columns: [
    {
      id: 'col-1',
      name: 'Todo',
      position: 0,
      cards: [
        {
          id: 'card-1',
          position: 0,
          issue: {
            number: 15,
            title: 'Add dark mode support',
            labels: [
              { name: 'enhancement', color: '#84CC16' },
              { name: 'ui', color: '#3B82F6' }
            ],
            assignees: [
              { username: 'bob', avatarUrl: null }
            ],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        },
        {
          id: 'card-2',
          position: 1,
          issue: {
            number: 16,
            title: 'Improve performance on mobile devices',
            labels: [
              { name: 'performance', color: '#F59E0B' },
              { name: 'mobile', color: '#EF4444' }
            ],
            assignees: [],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        },
        {
          id: 'card-3',
          position: 2,
          issue: null,
          note: 'Research new authentication methods for better security'
        }
      ]
    },
    {
      id: 'col-2',
      name: 'In Progress',
      position: 1,
      cards: [
        {
          id: 'card-4',
          position: 0,
          issue: {
            number: 14,
            title: 'Fix memory leak in file upload component',
            labels: [
              { name: 'bug', color: '#EF4444' },
              { name: 'priority:high', color: '#DC2626' }
            ],
            assignees: [
              { username: 'charlie', avatarUrl: null }
            ],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        },
        {
          id: 'card-5',
          position: 1,
          issue: null,
          note: 'Set up CI/CD pipeline for automatic deployments'
        }
      ]
    },
    {
      id: 'col-3',
      name: 'Review',
      position: 2,
      cards: [
        {
          id: 'card-6',
          position: 0,
          issue: {
            number: 13,
            title: 'Add comprehensive API documentation',
            labels: [
              { name: 'documentation', color: '#8B5CF6' }
            ],
            assignees: [
              { username: 'alice', avatarUrl: null }
            ],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        }
      ]
    },
    {
      id: 'col-4',
      name: 'Done',
      position: 3,
      cards: [
        {
          id: 'card-7',
          position: 0,
          issue: {
            number: 12,
            title: 'Implement user authentication',
            labels: [
              { name: 'feature', color: '#10B981' },
              { name: 'auth', color: '#6366F1' }
            ],
            assignees: [
              { username: 'alice', avatarUrl: null }
            ],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        },
        {
          id: 'card-8',
          position: 1,
          issue: {
            number: 11,
            title: 'Set up project structure and dependencies',
            labels: [
              { name: 'setup', color: '#64748B' }
            ],
            assignees: [
              { username: 'bob', avatarUrl: null }
            ],
            repository: {
              owner: 'alice',
              name: 'demo-project'
            }
          },
          note: null
        }
      ]
    }
  ],
  createdAt: '2024-01-10T09:00:00Z',
  updatedAt: '2024-01-20T14:30:00Z'
};

function mapApiCard(c: ApiCard, owner: string, repo: string): any {
  return {
    id: c.id,
    position: c.position,
    issue: c.issue
      ? {
          number: c.issue.number,
          title: c.issue.title,
          labels: (c.issue.labels || []).map((l) => ({ name: l.name, color: l.color })),
          assignees: (c.issue.assignees || []).map((a) => ({
            username: a.username,
            avatarUrl: a.avatar_url || null,
          })),
          // The card's issue carries no repository in ProjectCardResponse, so default to
          // the project's resolved repo.
          repository: c.issue.repository
            ? { owner: c.issue.repository.owner, name: c.issue.repository.name }
            : { owner, name: repo },
        }
      : null,
    note: c.note || null,
  };
}

function mapApiProject(p: ApiProject, id: string, owner: string, repo: string): typeof mockProject {
  const columns = (p.columns || []).map((col) => ({
    id: col.id,
    name: col.name,
    position: col.position,
    cards: (col.cards || []).map((c) => mapApiCard(c, owner, repo)),
  }));

  return {
    id: p.id || id,
    title: p.name,
    description: p.description || '',
    state: p.state || 'open',
    owner: {
      username: owner || 'unknown',
      avatarUrl: null,
    },
    collaborators: [],
    columns,
    createdAt: p.created_at,
    updatedAt: p.updated_at,
  };
}

export default function ProjectPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const searchParams = useSearchParams();

  // Repo context. Prefer the owner/repo passed via query string (set by the projects
  // list links). If accessed directly, fall back to scanning the user's repos for one
  // that contains this project id, since there is no cross-repo project endpoint.
  const [owner, setOwner] = useState<string | null>(searchParams.get('owner'));
  const [repo, setRepo] = useState<string | null>(searchParams.get('repo'));
  const [apiProject, setApiProject] = useState<ApiProject | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError(null);
      try {
        // 1. If owner/repo are known, fetch directly.
        if (owner && repo) {
          const proj = await apiFetch<ApiProject>(`/repos/${owner}/${repo}/projects/${id}`);
          if (!cancelled) setApiProject(proj);
          return;
        }

        // 2. Otherwise scan the user's repos to find the one holding this project.
        const reposRes = await apiFetch<ReposResponse>('/repos');
        for (const r of reposRes.repositories || []) {
          const rOwner = r.owner?.username;
          if (!rOwner) continue;
          try {
            const proj = await apiFetch<ApiProject>(`/repos/${rOwner}/${r.name}/projects/${id}`);
            if (!cancelled) {
              setOwner(rOwner);
              setRepo(r.name);
              setApiProject(proj);
            }
            return;
          } catch {
            // Not in this repo — keep scanning.
          }
        }
        if (!cancelled) setApiProject(null);
      } catch (err: any) {
        if (!cancelled) setError(err.message || 'Failed to load project');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [id, owner, repo]);

  // Real signed-in user for the board's "current user" context — no demo alice.
  const { user: currentUser } = useCurrentUser();
  const user = currentUser
    ? { ...currentUser, createdAt: '', updatedAt: '' }
    : { id: '', username: '', email: '', createdAt: '', updatedAt: '' };

  // Real API data only — a missing project shows a not-found state (no mock fallback).
  const project = apiProject && owner && repo ? mapApiProject(apiProject, id, owner, repo) : null;

  const breadcrumbs = [
    { title: 'Projects', href: '/repositories' },
    { title: project?.title || 'Loading...', isCurrentPage: true }
  ];

  return (
    <div className="min-h-screen bg-background">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      {/* Loading state */}
      {loading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      )}

      {/* Not found — no mock fallback */}
      {!loading && !project && (
        <div className="container mx-auto px-4 py-16 flex flex-col items-center text-center">
          <h2 className="text-lg font-semibold mb-1">Board not found</h2>
          <p className="text-sm text-muted-foreground">This board doesn&apos;t exist or was removed.</p>
        </div>
      )}

      {!loading && project && owner && repo && (
        <KanbanBoard project={project} user={user} owner={owner} repo={repo} />
      )}
    </div>
  );
}
