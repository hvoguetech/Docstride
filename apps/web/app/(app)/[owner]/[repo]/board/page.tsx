'use client';

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { KanbanBoard } from '@/app/(app)/projects/[id]/kanban-board';
import { Button } from '@/components/ui/button';
import { Kanban, BarChart3, Loader2, AlertTriangle } from 'lucide-react';

// --- API shapes (mirror the backend ProjectResponse; field is `name`, not `title`) ---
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
  name: string;
  description: string | null;
  state: string;
  repository_id?: string | null;
  columns?: ApiColumn[];
  created_at: string;
  updated_at: string;
}

interface ProjectListResponse {
  projects: ApiProject[];
  total: number;
}

function mapApiCard(c: ApiCard, owner: string, repo: string) {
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
            : { owner, name: repo },
        }
      : null,
    note: c.note || null,
  };
}

function mapApiProject(p: ApiProject, owner: string, repo: string) {
  return {
    id: p.id,
    title: p.name,
    description: p.description || '',
    state: p.state || 'open',
    owner: { username: owner || 'unknown', avatarUrl: null },
    collaborators: [],
    columns: (p.columns || []).map((col) => ({
      id: col.id,
      name: col.name,
      position: col.position,
      cards: (col.cards || []).map((c) => mapApiCard(c, owner, repo)),
    })),
    createdAt: p.created_at,
    updatedAt: p.updated_at,
  };
}

export default function BoardPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner as string;
  const repo = params.repo as string;
  const [view, setView] = useState<'board' | 'gantt'>('board');

  const [apiProject, setApiProject] = useState<ApiProject | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Real signed-in user for the board's "current user" context (no demo alice).
  const { user: currentUser } = useCurrentUser();
  const user = { username: currentUser?.username ?? '', avatarUrl: currentUser?.avatarUrl ?? null };

  // Load this repo's board from the API: list its projects, then fetch the most recent
  // one in full (the /projects/{id} endpoint eager-loads columns → cards → issues).
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      setError(null);
      try {
        const list = await apiFetch<ProjectListResponse>(`/repos/${owner}/${repo}/projects`);
        const projects = list.projects || [];
        if (projects.length === 0) {
          if (!cancelled) setApiProject(null);
          return;
        }
        const full = await apiFetch<ApiProject>(
          `/repos/${owner}/${repo}/projects/${projects[0].id}`
        );
        if (!cancelled) setApiProject(full);
      } catch (err: any) {
        if (!cancelled) setError(err.message || 'Failed to load board');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [owner, repo]);

  const project = apiProject ? mapApiProject(apiProject, owner, repo) : null;

  // Board / Gantt view switch (shared across both views).
  const viewToggle = (
    <div className="flex items-center gap-2 mb-4">
      <div className="flex border rounded-lg overflow-hidden">
        <button
          onClick={() => setView('board')}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium transition-colors ${
            view === 'board'
              ? 'bg-primary text-primary-foreground'
              : 'hover:bg-muted text-muted-foreground'
          }`}
        >
          <Kanban className="h-4 w-4" />
          Board
        </button>
        <button
          onClick={() => setView('gantt')}
          className={`flex items-center gap-1.5 px-3 py-1.5 text-sm font-medium border-l transition-colors ${
            view === 'gantt'
              ? 'bg-primary text-primary-foreground'
              : 'hover:bg-muted text-muted-foreground'
          }`}
        >
          <BarChart3 className="h-4 w-4" />
          Gantt
        </button>
      </div>
    </div>
  );

  if (view === 'gantt') {
    return (
      <div>
        {viewToggle}
        <div className="border rounded-lg p-8 text-center text-muted-foreground">
          <BarChart3 className="h-10 w-10 mx-auto mb-3" />
          <p className="font-medium">Gantt View</p>
          <p className="text-sm mt-1">Timeline view coming soon for boards.</p>
          {apiProject && (
            <Button variant="outline" size="sm" className="mt-3" asChild>
              <Link href={`/projects/${apiProject.id}/gantt?owner=${owner}&repo=${repo}`}>
                View standalone Gantt chart
              </Link>
            </Button>
          )}
        </div>
      </div>
    );
  }

  return (
    <div>
      {viewToggle}

      {loading && (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      )}

      {!loading && error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {!loading && !error && !project && (
        <div className="border rounded-lg p-12 text-center">
          <Kanban className="h-10 w-10 mx-auto mb-3 text-muted-foreground/40" />
          <p className="font-medium">No board yet</p>
          <p className="text-sm text-muted-foreground mt-1">
            This project doesn&apos;t have a board yet.
          </p>
          <Button variant="outline" size="sm" className="mt-4" asChild>
            <Link href="/repositories">Go to Projects</Link>
          </Button>
        </div>
      )}

      {!loading && !error && project && (
        <KanbanBoard
          project={project}
          user={user}
          owner={owner}
          repo={repo}
          openHref={`/projects/${project.id}?owner=${owner}&repo=${repo}`}
        />
      )}
    </div>
  );
}
