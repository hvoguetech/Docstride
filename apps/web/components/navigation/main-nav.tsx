'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import {
  FolderOpen,
  GitBranch,
  Kanban,
  LayoutGrid,
  Target,
  FileText,
  Tags,
  Calendar,
  Settings,
  Zap,
  Building2,
  BarChart3,
  Bot,
  MessageSquare,
  Activity,
  ShieldCheck,
  Repeat,
  BookOpen,
  CircleDot,
  Users,
  LifeBuoy,
  Boxes,
  Sparkles,
  Inbox,
  StickyNote,
  Compass,
  Rocket,
  PanelLeftClose,
  PanelLeftOpen,
} from 'lucide-react';

interface NavItem {
  title: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  description?: string;
  // Rendered as a plain <a> (full navigation) — used for routes served by a
  // different app behind a rewrite, e.g. the docs site at /docs.
  external?: boolean;
}

const navigation: NavItem[] = [
  {
    title: 'Builder',
    href: '/builder',
    icon: Sparkles,
    description: 'Chat → spec, plan, and preview in one workspace; project actions live on each row'
  },
  {
    title: 'Projects',
    href: '/projects',
    icon: FolderOpen,
    description: 'Jump into a project’s issues (switch projects from the Issues header)'
  },
  {
    title: 'Reviews',
    href: '/reviews',
    icon: MessageSquare,
    description: 'Pending reviews'
  },
  {
    title: 'Fleet',
    href: '/fleet',
    icon: Activity,
    description: 'Live agent fleet'
  },
  {
    title: 'Inbox',
    href: '/inbox',
    icon: Inbox,
    description: 'Your @mentions'
  },
  {
    title: 'Workspace',
    href: '/workspaces',
    icon: Building2,
    description: 'Cross-project workspace'
  },
  {
    title: 'Docs',
    href: '/user-guide.html',
    icon: BookOpen,
    description: 'Product documentation (user guide)',
    external: true
  },
  {
    title: 'Settings',
    href: '/settings',
    icon: Settings,
    description: 'Workspace settings — storage, integrations, keys'
  }
];

// Project-specific navigation (shown when inside a project)
export function getRepoNavigation(owner: string, repo: string): NavItem[] {
  return [
    {
      title: 'Specs',
      href: `/${owner}/${repo}/docs`,
      icon: FileText
    },
    {
      title: 'Spec Board',
      href: `/${owner}/${repo}/specs`,
      icon: LayoutGrid
    },
    {
      title: 'Issues',
      href: `/${owner}/${repo}/issues`,
      icon: CircleDot
    },
    {
      title: 'Notes',
      href: `/${owner}/${repo}/notes`,
      icon: StickyNote
    },
    {
      title: 'Board',
      href: `/${owner}/${repo}/board`,
      icon: Kanban
    },
    {
      title: 'Groups',
      href: `/${owner}/${repo}/groups`,
      icon: Boxes
    },
    {
      title: 'Releases',
      href: `/${owner}/${repo}/releases`,
      icon: Calendar
    },
    {
      title: 'Agent',
      href: `/${owner}/${repo}/agent`,
      icon: Bot
    },
    {
      title: 'Migrate',
      href: `/${owner}/${repo}/migrate`,
      icon: Rocket
    },
    {
      title: 'Runs',
      href: `/${owner}/${repo}/runs`,
      icon: Activity
    },
    {
      title: 'Directions',
      href: `/${owner}/${repo}/directions`,
      icon: Compass
    },
    {
      title: 'Proposals',
      href: `/${owner}/${repo}/proposals`,
      icon: Inbox
    },
    {
      title: 'CI',
      href: `/${owner}/${repo}/ci`,
      icon: ShieldCheck
    },
    {
      title: 'Rework',
      href: `/${owner}/${repo}/rework`,
      icon: Repeat
    },
    {
      title: 'Automations',
      href: `/${owner}/${repo}/automations`,
      icon: Zap
    },
    {
      title: 'Prompts',
      href: `/${owner}/${repo}/prompts`,
      icon: Sparkles
    },
    {
      title: 'Settings',
      href: `/${owner}/${repo}/settings`,
      icon: Settings
    },
  ];
}

export function MainNav() {
  const pathname = usePathname();

  // Live unread @mention count for the Inbox badge (polls; fails silently).
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8">
      {navigation.map((item) => {
        const Icon = item.icon;
        const isActive = pathname === item.href ||
          (item.href !== '/' && pathname.startsWith(item.href));

        const className = cn(
          "flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary",
          isActive ? "text-primary" : "text-muted-foreground"
        );

        const showBadge = item.title === 'Inbox' && unread > 0;
        const label = (
          <>
            <span className="relative inline-flex">
              <Icon className="h-4 w-4" />
              {showBadge && (
                <span className="absolute -right-2 -top-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground">
                  {unread > 9 ? '9+' : unread}
                </span>
              )}
            </span>
            <span>{item.title}</span>
          </>
        );

        // The docs site is a separate app behind a rewrite — use a full
        // navigation so we don't attempt a client-side RSC transition into it.
        if (item.external) {
          return (
            <a key={item.href} href={item.href} className={className}>
              {label}
            </a>
          );
        }

        return (
          <Link
            key={item.href}
            href={item.href}
            className={className}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

// Workspace-scoped navigation (shown when inside a workspace)
export function getWorkspaceNavigation(slug: string): NavItem[] {
  return [
    // "Overview" tab intentionally omitted — it duplicated the workspace landing (clicking the
    // workspace already opens the overview), so the tab was redundant.
    {
      title: 'Team',
      href: `/workspaces/${slug}/team`,
      icon: Users,
    },
    {
      title: 'Roles',
      href: `/workspaces/${slug}/roles`,
      icon: ShieldCheck,
    },
    {
      title: 'Doc Categories',
      href: `/workspaces/${slug}/document-categories`,
      icon: Tags,
    },
    {
      title: 'Skills',
      href: `/workspaces/${slug}/skills`,
      icon: Sparkles,
    },
    {
      title: 'Agents',
      href: `/workspaces/${slug}/agents`,
      icon: Bot,
    },
    {
      title: 'Support',
      href: `/workspaces/${slug}/support`,
      icon: LifeBuoy,
    },
  ];
}

export function WorkspaceNav({ slug }: { slug: string }) {
  const pathname = usePathname();
  // Role-aware: a user who is ONLY a support client of this workspace (not a member)
  // sees just the portal — not the PM/console tabs. Defaults to the full nav on any
  // error so members are never under-served.
  const { data: access } = useQuery<{ is_staff: boolean; is_client: boolean }>({
    queryKey: ['support-access', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/support/access`),
    retry: false,
  });
  const clientOnly = !!access && access.is_client && !access.is_staff;
  const items = clientOnly
    ? [{ title: 'Support', href: `/workspaces/${slug}/support/portal`, icon: LifeBuoy }]
    : getWorkspaceNavigation(slug);

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8 border-b">
      <div className="flex items-center space-x-2 py-4">
        <Building2 className="h-5 w-5 text-muted-foreground" />
        <span className="font-semibold">{slug}</span>
      </div>
      <div className="flex items-center space-x-4 ml-8">
        {items.map((item) => {
          const Icon = item.icon;
          // Overview is active only on the exact workspace root; other tabs match by prefix.
          const isOverview = item.href === `/workspaces/${slug}`;
          const isActive = isOverview
            ? pathname === item.href
            : pathname.startsWith(item.href);

          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                "flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary py-4 border-b-2 border-transparent",
                isActive ? "text-primary border-primary" : "text-muted-foreground"
              )}
            >
              <Icon className="h-4 w-4" />
              <span>{item.title}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}

const REPO_NAV_PINNED_KEY = 'repo-nav-pinned';

// Vertical left rail. Two modes, toggled by the pin button and remembered in localStorage:
//   • unpinned (default): collapsed to icons (w-14); hovering expands a drawer (w-56) that
//     OVERLAYS the page (the w-14 slot stays reserved, so content doesn't reflow).
//   • pinned: stays open at w-56 and PUSHES content (the slot widens to w-56).
// Sits under the global h-16 top header (sticky top-16).
export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const pathname = usePathname();
  const repoNav = getRepoNavigation(owner, repo);

  // Persisted open/closed preference. Starts collapsed for SSR, then hydrates from storage.
  const [pinned, setPinned] = useState(false);
  useEffect(() => {
    try { setPinned(window.localStorage.getItem(REPO_NAV_PINNED_KEY) === '1'); } catch { /* ignore */ }
  }, []);
  const togglePin = () =>
    setPinned((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(REPO_NAV_PINNED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  // Pinned → always-open + labels shown; unpinned → collapsed with hover-to-peek.
  const slotWidth = pinned ? 'w-56' : 'w-14';
  const navWidth = pinned ? 'w-56' : 'w-14 hover:w-56';
  const labelCls = pinned
    ? 'opacity-100'
    : 'opacity-0 transition-opacity duration-200 group-hover:opacity-100';

  return (
    <div className={cn('sticky top-16 h-[calc(100vh-4rem)] shrink-0 z-40', slotWidth)}>
      <nav
        className={cn(
          'group absolute inset-y-0 left-0 flex flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out',
          navWidth,
          !pinned && 'hover:shadow-lg',
        )}
      >
        {/* Repo header — a project switcher (dropdown) instead of static text */}
        <ProjectSwitcher owner={owner} repo={repo} variant="rail" expanded={pinned} />

        {/* Items */}
        <div className="flex flex-1 flex-col gap-1 overflow-y-auto py-2">
          {repoNav.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href ||
              (item.href !== `/${owner}/${repo}` && pathname.startsWith(item.href));

            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.title}
                className={cn(
                  "mx-2 flex items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium transition-colors hover:bg-muted",
                  isActive ? "bg-muted text-primary" : "text-muted-foreground hover:text-foreground"
                )}
              >
                <Icon className="h-5 w-5 shrink-0" />
                <span className={cn('whitespace-nowrap', labelCls)}>
                  {item.title}
                </span>
              </Link>
            );
          })}
        </div>

        {/* Pin / collapse toggle — keeps the rail open or collapsed permanently. */}
        <div className="shrink-0 border-t p-2">
          <button
            type="button"
            onClick={togglePin}
            title={pinned ? 'Collapse sidebar' : 'Keep sidebar open'}
            aria-pressed={pinned}
            className="flex w-full items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            {pinned ? <PanelLeftClose className="h-5 w-5 shrink-0" /> : <PanelLeftOpen className="h-5 w-5 shrink-0" />}
            <span className={cn('whitespace-nowrap', labelCls)}>
              {pinned ? 'Collapse' : 'Keep open'}
            </span>
          </button>
        </div>
      </nav>
    </div>
  );
}