'use client';

/**
 * Project switcher — a dropdown that changes which project's Issues you're viewing.
 * Lives in the Issues header. Also records the active project in localStorage so the
 * top-nav "Projects" link (the /projects resolver) can return you to the last one.
 */

import { useEffect, useMemo } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { FolderOpen, ChevronDown, Check, Plus, LayoutGrid } from 'lucide-react';
import { ROUTES } from '@/lib/routes';

export const LAST_PROJECT_KEY = 'last-project';

interface Repo {
  id?: string;
  name: string;
  owner?: { username: string } | null;
  workspace_id?: string | null;
}

export function ProjectSwitcher({
  owner,
  repo,
  variant = 'button',
  expanded = false,
}: {
  owner: string;
  repo: string;
  // 'button' — the pill in the Issues header. 'rail' — the card at the top of the left project
  // rail: the project's initial only when the rail is collapsed; initial + workspace + project
  // name + chevron when it's open.
  variant?: 'button' | 'rail';
  // 'rail' only: whether the rail is open (full width) or collapsed (icon-only).
  expanded?: boolean;
}) {
  const router = useRouter();
  const { data } = useApi<{ repositories: Repo[] }>('/repos');
  const repos = useMemo(
    () => (data?.repositories ?? []).filter((r) => r.owner?.username),
    [data],
  );

  // Rail subtitle: the project's workspace name (personal projects show the owner). Same query
  // key + fn as the app rail's workspace switcher, so the request is shared, not repeated.
  const { data: wsData } = useQuery<{ workspaces: { id: string; slug: string; name?: string }[] }>({
    queryKey: ['workspaces-nav'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
    enabled: variant === 'rail',
  });
  const current = repos.find((r) => r.owner?.username === owner && r.name === repo);
  const workspaceName = current?.workspace_id
    ? wsData?.workspaces?.find((w) => w.id === current.workspace_id)?.name
    : undefined;
  const context = workspaceName || owner;
  const initial = (repo.charAt(0) || '?').toUpperCase();

  // Remember the active project so the top-nav "Projects" link returns here.
  useEffect(() => {
    if (owner && repo) {
      try { window.localStorage.setItem(LAST_PROJECT_KEY, `${owner}/${repo}`); } catch { /* ignore */ }
    }
  }, [owner, repo]);

  const go = (o: string, r: string) => {
    if (o === owner && r === repo) return;
    // From the sidebar, switching opens the project like everywhere else (its Specs page in
    // Documents); the Issues page's own switcher keeps you on Issues.
    router.push(variant === 'rail' ? ROUTES.documentsProject(o, r) : `/${o}/${r}/issues`);
  };

  const trigger =
    variant === 'rail' ? (
      // Fits the w-14 → w-56 rail: the initial always shows; workspace, name + chevron when open.
      <button
        type="button"
        title={`${context} / ${repo} — switch project`}
        aria-label={`Switch project (current: ${repo})`}
        className={cn(
          'flex w-full items-center rounded-lg outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring',
          expanded ? 'gap-2.5 border bg-card p-2 text-left' : 'justify-center py-1.5',
        )}
      >
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-accent text-xs font-bold text-primary">
          {initial}
        </span>
        {expanded && (
          <>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[11px] leading-[14px] text-muted-foreground">{context}</span>
              <span className="block truncate text-sm font-semibold leading-[18px]">{repo}</span>
            </span>
            <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
          </>
        )}
      </button>
    ) : (
      <Button variant="outline" className="max-w-[260px] gap-2">
        <FolderOpen className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="truncate">{repo}</span>
        <ChevronDown className="h-4 w-4 shrink-0 opacity-60" />
      </Button>
    );

  const menu = (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{trigger}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-64 overflow-y-auto">
        <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">
          Switch project
        </DropdownMenuLabel>
        {repos.map((r) => {
          const o = r.owner!.username;
          const active = o === owner && r.name === repo;
          return (
            <DropdownMenuItem
              key={`${o}/${r.name}`}
              onClick={() => go(o, r.name)}
              className="justify-between gap-2"
            >
              <span className="truncate">{r.name}</span>
              {active && <Check className="h-4 w-4 shrink-0" />}
            </DropdownMenuItem>
          );
        })}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/repositories"><LayoutGrid className="mr-2 h-4 w-4" /> All projects</Link>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href="/repositories/new"><Plus className="mr-2 h-4 w-4" /> New project</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  return variant === 'rail' ? <div className="shrink-0 p-2">{menu}</div> : menu;
}
