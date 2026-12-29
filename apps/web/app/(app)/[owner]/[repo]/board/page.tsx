'use client';

import { useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { KanbanBoard } from '@/app/(app)/projects/[id]/kanban-board';
import { Button } from '@/components/ui/button';
import { RepoPage, RepoEmpty } from '@/components/shell/repo-page';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';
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

  const allCards = project ? project.columns.flatMap((c) => c.cards) : [];
  const doneCards = project?.columns.find((c) => c.name.toLowerCase() === 'done')?.cards.length ?? 0;

  // Board / Gantt view switch — the same pressed-in icon group as Issues' Table / Cards / Board.
  const views = [['board', Kanban, 'Board'], ['gantt', BarChart3, 'Gantt']] as const;
  const viewToggle = (
    <TooltipProvider delayDuration={200}>
      <div className="inset-well flex items-center gap-0.5 rounded-[10px] p-0.5" role="group" aria-label="View">
        {views.map(([v, Icon, t]) => (
          <Tooltip key={v}>
            <TooltipTrigger asChild>
              <button
                type="button"
                aria-label={t}
                aria-pressed={view === v}
                onClick={() => setView(v)}
                className={cn(
                  'flex h-[26px] w-7 items-center justify-center rounded-[7px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
                  view === v ? 'inset-well-thumb' : 'text-muted-foreground hover:bg-card/50 hover:text-foreground',
                )}
              >
                <Icon aria-hidden className="h-3.5 w-3.5" />
              </button>
            </TooltipTrigger>
            <TooltipContent side="bottom">{t}</TooltipContent>
          </Tooltip>
        ))}
      </div>
    </TooltipProvider>
  );

  // Progress: cards in the Done column out of all cards, as a bar with the count beside it.
  const donePct = allCards.length > 0 ? Math.round((doneCards / allCards.length) * 100) : 0;
  const progress = project && (
    <div
      className="flex shrink-0 items-center gap-2"
      title={`${doneCards} of ${allCards.length} cards done (${donePct}%)`}
    >
      <div
        role="progressbar"
        aria-label="Cards done"
        aria-valuemin={0}
        aria-valuemax={allCards.length}
        aria-valuenow={doneCards}
        className="h-1.5 w-32 overflow-hidden rounded-full bg-foreground/[0.08]"
      >
        <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: `${donePct}%` }} />
      </div>
      <span className="text-[12.5px] text-muted-foreground tabular-nums">
        {doneCards} / {allCards.length} done
      </span>
    </div>
  );

  // Under the headline: the board's name, state and description on the left; progress and the
  // Board / Gantt switch on the right.
  const toolbar = (
    <>
    {project && (
    <div className="flex min-w-0 items-center gap-2">
      <span className="truncate text-[14px] font-semibold">{project.title}</span>
      <span
        className={cn(
          'inline-flex h-5 shrink-0 items-center rounded-full px-2 text-[11px] font-semibold capitalize',
          project.state === 'open'
            ? 'bg-green-100 text-green-800 dark:bg-green-950/60 dark:text-green-300'
            : 'bg-muted text-muted-foreground',
        )}
      >
        {project.state}
      </span>
      {project.description && (
        <span className="truncate text-[12.5px] text-muted-foreground">· {project.description}</span>
      )}
    </div>
    )}
    <div className="ml-auto flex items-center gap-3">
      {progress}
      {viewToggle}
    </div>
    </>
  );

  return (
    <RepoPage
      owner={owner}
      repo={repo}
      tab="board"
      icon={Kanban}
      title="Board"
      toolbar={toolbar}
      bodyClassName={view === 'board' && project && !loading && !error ? 'flex flex-col overflow-hidden' : undefined}
    >
      {loading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      ) : error ? (
        <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      ) : !project ? (
        <RepoEmpty
          icon={Kanban}
          title="No board yet"
          action={
            <Button variant="outline" size="sm" asChild>
              <Link href="/repositories">Go to Projects</Link>
            </Button>
          }
        >
          This project doesn&apos;t have a board yet.
        </RepoEmpty>
      ) : view === 'gantt' ? (
        <RepoEmpty
          icon={BarChart3}
          title="Gantt view"
          action={
            apiProject && (
              <Button variant="outline" size="sm" asChild>
                <Link href={`/projects/${apiProject.id}/gantt?owner=${owner}&repo=${repo}`}>
                  View standalone Gantt chart
                </Link>
              </Button>
            )
          }
        >
          Timeline view coming soon for boards.
        </RepoEmpty>
      ) : (
        <KanbanBoard project={project} user={user} owner={owner} repo={repo} embedded />
      )}
    </RepoPage>
  );
}
