'use client';

import { useParams } from 'next/navigation';
import { useApi } from '@/lib/use-api';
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

interface ApiProject {
  id: string;
  title: string;
  description: string | null;
  state: string;
  owner_id: string;
  columns?: ApiColumn[];
  created_at: string;
  updated_at: string;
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

function mapApiCard(c: ApiCard): any {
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
          repository: c.issue.repository
            ? { owner: c.issue.repository.owner, name: c.issue.repository.name }
            : { owner: 'alice', name: 'demo-project' },
        }
      : null,
    note: c.note || null,
  };
}

function mapApiProject(p: ApiProject, id: string): typeof mockProject {
  const columns = (p.columns || []).map((col) => ({
    id: col.id,
    name: col.name,
    position: col.position,
    cards: (col.cards || []).map(mapApiCard),
  }));

  return {
    id: p.id || id,
    title: p.title,
    description: p.description || '',
    state: p.state || 'open',
    owner: {
      username: p.owner_id || 'unknown',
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

  const { data: apiProject, loading, error } = useApi<ApiProject>(
    `/repos/alice/demo-project/projects/${id}`
  );

  const user = {
    id: 'demo-user-id',
    username: 'alice',
    email: 'alice@example.com',
    createdAt: '2024-01-01T00:00:00Z',
    updatedAt: '2024-01-20T00:00:00Z'
  };

  // Use API data when available, fall back to mock
  const project = apiProject
    ? mapApiProject(apiProject, id)
    : (loading ? null : { ...mockProject, id });

  const breadcrumbs = [
    { title: 'Projects', href: '/projects' },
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

      {/* Error banner (non-blocking, mock data shown) */}
      {error && !loading && (
        <div className="container mx-auto px-4">
          <div className="rounded-md bg-yellow-50 p-3 mb-4">
            <p className="text-sm text-yellow-700">
              Could not load from API, showing cached data. {error}
            </p>
          </div>
        </div>
      )}

      {!loading && project && (
        <KanbanBoard project={project} user={user} />
      )}
    </div>
  );
}
