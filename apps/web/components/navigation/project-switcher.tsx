'use client';

/**
 * Project switcher — a dropdown that changes which project's Issues you're viewing.
 * Lives in the Issues header. Also records the active project in localStorage so the
 * top-nav "Projects" link (the /projects resolver) can return you to the last one.
 */

import { useEffect, useMemo } from 'react';
import { useRouter } from 'next/navigation';
import Link from '@/components/app-link';
import { openNewProject } from '@/lib/new-project-events';
import { useApi } from '@/lib/use-api';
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

export const LAST_PROJECT_KEY = 'last-project';

interface Repo {
  id?: string;
  name: string;
  owner?: { username: string } | null;
}

export function ProjectSwitcher({
  owner,
  repo,
  variant = 'button',
  expanded = false,
  tab = 'issues',
}: {
  owner: string;
  repo: string;
  // 'button' — the pill in the Issues header. 'rail' — the header of the collapsible left project
  // rail: icon-only when collapsed, name + chevron fade in as the rail expands on hover.
  variant?: 'button' | 'rail';
  // 'rail' only: when the rail is pinned open, keep the name + chevron always visible rather than
  // gating them behind the rail's hover.
  expanded?: boolean;
  // The project section to open after switching (the page you're on: 'issues', 'notes', …).
  tab?: string;
}) {
  const router = useRouter();
  const { data } = useApi<{ repositories: Repo[] }>('/repos');
  const repos = useMemo(
    () => (data?.repositories ?? []).filter((r) => r.owner?.username),
    [data],
  );

  // Remember the active project so the top-nav "Projects" link returns here.
  useEffect(() => {
    if (owner && repo) {
      try { window.localStorage.setItem(LAST_PROJECT_KEY, `${owner}/${repo}`); } catch { /* ignore */ }
    }
  }, [owner, repo]);

  const go = (o: string, r: string) => {
    if (o === owner && r === repo) return;
    router.push(`/${o}/${r}/${tab}`);
  };

  const trigger =
    variant === 'rail' ? (
      // Fits the w-14 → w-56 rail: icon always shows; name + chevron reveal on the rail's hover
      // (the parent <nav class="group">), matching the other rail items.
      <button
        type="button"
        title={`${repo} — switch project`}
        className="flex h-14 w-full shrink-0 items-center gap-2 border-b px-[1.125rem] outline-none hover:bg-muted focus-visible:bg-muted"
      >
        <FolderOpen className="h-5 w-5 shrink-0 text-muted-foreground" />
        {expanded && (
          <>
            <span className="min-w-0 flex-1 truncate whitespace-nowrap text-left font-semibold">
              {repo}
            </span>
            <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
          </>
        )}
      </button>
    ) : (
      // Compact pill (h-8) so it sits on the Issues headline row without making it taller.
      <Button variant="outline" size="sm" className="h-8 max-w-[240px] gap-1.5 px-2.5 text-[13px] font-medium">
        <FolderOpen className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <span className="truncate">{repo}</span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 opacity-60" />
      </Button>
    );

  return (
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
        <DropdownMenuItem onClick={openNewProject} className="cursor-pointer">
          <Plus className="mr-2 h-4 w-4" /> New project
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
