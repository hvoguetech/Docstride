'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { KanbanBoard } from '@/app/(app)/projects/[id]/kanban-board';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Kanban, BarChart3, Loader2 } from 'lucide-react';
import Link from 'next/link';

// Mock project data (same as projects/[id]/page.tsx)
const mockProject = {
  id: 'board-1',
  title: 'Project Board',
  description: '',
  state: 'open',
  owner: { username: 'alice', avatarUrl: null },
  collaborators: [
    { username: 'alice', avatarUrl: null },
    { username: 'bob', avatarUrl: null },
    { username: 'charlie', avatarUrl: null },
  ],
  columns: [
    {
      id: 'col-1', name: 'To Do', position: 0,
      cards: [
        { id: 'card-1', position: 0, issue: { number: 3, title: 'Add OAuth2 Google Sign-In', labels: [{ name: 'feature', color: '#10B981' }], assignees: [{ username: 'charlie', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
        { id: 'card-2', position: 1, issue: { number: 6, title: 'Add comprehensive API documentation', labels: [{ name: 'documentation', color: '#8B5CF6' }], assignees: [{ username: 'alice', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
        { id: 'card-3', position: 2, issue: { number: 7, title: 'Implement two-factor authentication', labels: [{ name: 'feature', color: '#10B981' }, { name: 'security', color: '#DC2626' }], assignees: [], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
      ],
    },
    {
      id: 'col-2', name: 'In Progress', position: 1,
      cards: [
        { id: 'card-4', position: 0, issue: { number: 4, title: 'Implement dark mode across all components', labels: [{ name: 'enhancement', color: '#84CC16' }, { name: 'ui', color: '#3B82F6' }], assignees: [{ username: 'bob', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
        { id: 'card-5', position: 1, issue: { number: 5, title: 'Improve page load performance on mobile', labels: [{ name: 'performance', color: '#F59E0B' }], assignees: [{ username: 'alice', avatarUrl: null }, { username: 'charlie', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
        { id: 'card-6', position: 2, issue: { number: 9, title: 'Fix memory leak in file upload component', labels: [{ name: 'bug', color: '#EF4444' }], assignees: [{ username: 'charlie', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
      ],
    },
    {
      id: 'col-3', name: 'In Review', position: 2,
      cards: [
        { id: 'card-7', position: 0, issue: { number: 10, title: 'Set up CI/CD pipeline with GitHub Actions', labels: [{ name: 'devops', color: '#64748B' }], assignees: [{ username: 'alice', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
      ],
    },
    {
      id: 'col-4', name: 'Done', position: 3,
      cards: [
        { id: 'card-8', position: 0, issue: { number: 1, title: 'Implement user registration flow', labels: [{ name: 'feature', color: '#10B981' }], assignees: [{ username: 'alice', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
        { id: 'card-9', position: 1, issue: { number: 2, title: 'Fix login page not redirecting after authentication', labels: [{ name: 'bug', color: '#EF4444' }], assignees: [{ username: 'bob', avatarUrl: null }], repository: { owner: 'alice', name: 'demo-project' } }, note: null },
      ],
    },
  ],
  createdAt: '2024-01-10T09:00:00Z',
  updatedAt: '2024-01-20T14:30:00Z',
};

export default function BoardPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const [view, setView] = useState<'board' | 'gantt'>('board');

  // Real signed-in user (no demo alice). The board content below is still mock data —
  // see follow-up to load it from the API — but the "current user" must be real.
  const { user: currentUser } = useCurrentUser();
  const user = currentUser ?? { username: '', email: '' };

  const project = {
    ...mockProject,
    title: `${repo} Board`,
  };

  if (view === 'gantt') {
    return (
      <div>
        <div className="flex items-center gap-2 mb-4">
          <div className="flex border rounded-lg overflow-hidden">
            <button
              onClick={() => setView('board')}
              className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium hover:bg-muted text-muted-foreground transition-colors"
            >
              <Kanban className="h-4 w-4" />
              Board
            </button>
            <span className="flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium bg-primary text-primary-foreground border-l">
              <BarChart3 className="h-4 w-4" />
              Gantt
            </span>
          </div>
        </div>
        <div className="border rounded-lg p-8 text-center text-muted-foreground">
          <BarChart3 className="h-10 w-10 mx-auto mb-3" />
          <p className="font-medium">Gantt View</p>
          <p className="text-sm mt-1">Timeline view coming soon for project boards.</p>
          <Button variant="outline" size="sm" className="mt-3" asChild>
            <Link href={`/projects/1/gantt`}>View standalone Gantt chart</Link>
          </Button>
        </div>
      </div>
    );
  }

  return <KanbanBoard project={project} user={user} />;
}