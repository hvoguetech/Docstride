'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import {
  FolderOpen,
  GitBranch,
  Kanban,
  LayoutGrid,
  Target,
  FileText,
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
  Cpu,
  SlidersHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  ChevronDown,
  ChevronRight,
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
    description: 'Chat → spec, plan, and preview in one workspace'
  },
  {
    title: 'Chat',
    href: '/chat',
    icon: MessageSquare,
    description: 'Conversations — resume past sessions, turn any into a spec'
  },
  {
    title: 'Projects',
    href: '/projects',
    icon: FolderOpen,
    description: 'Browse, create, and manage every project and its team'
  },
  {
    title: 'Documents',
    href: '/documents',
    icon: FileText,
    description: 'Workspace knowledge — docs & folders, independent of projects'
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
  }
  // 'Settings' moved into the workspace nav — settings are workspace-scoped (storage,
  // integrations, keys), so they live under Workspace › Settings.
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
  const { user } = useCurrentUser();

  // Live unread @mention count for the Inbox badge (polls; fails silently).
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  // Platform superadmins get the cross-workspace AI stage config console.
  const items: NavItem[] = user?.isSuperadmin
    ? [...navigation, {
        title: 'Platform AI',
        href: '/admin/ai-config',
        icon: SlidersHorizontal,
        description: 'Platform-admin AI config across all workspaces (superadmin)',
      }]
    : navigation;

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8">
      {items.map((item) => {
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
      title: 'Document Types',
      href: `/workspaces/${slug}/document-templates`,
      icon: FileText,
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
      title: 'Pipelines',
      href: `/workspaces/${slug}/pipelines`,
      icon: GitBranch,
    },
    {
      title: 'Connections',
      href: `/workspaces/${slug}/connections`,
      icon: Plug,
    },
    {
      title: 'AI Models',
      href: `/workspaces/${slug}/ai-settings`,
      icon: Cpu,
    },
    {
      title: 'Support',
      href: `/workspaces/${slug}/support`,
      icon: LifeBuoy,
    },
    {
      title: 'Settings',
      href: `/workspaces/${slug}/settings`,
      icon: Settings,
    },
  ];
}

// The workspace items surfaced INLINE in the app left rail (atlas #530), under an expandable
// "Workspace" group pointed at the active workspace. A curated subset (Capabilities · People &
// access · Config & support); Connections / AI Models stay under the in-workspace tabs for now.
export function getWorkspaceRailItems(slug: string): NavItem[] {
  return [
    { title: 'Agents', href: `/workspaces/${slug}/agents`, icon: Bot },
    { title: 'Skills', href: `/workspaces/${slug}/skills`, icon: Sparkles },
    { title: 'Pipelines', href: `/workspaces/${slug}/pipelines`, icon: GitBranch },
    { title: 'Team', href: `/workspaces/${slug}/team`, icon: Users },
    { title: 'Roles', href: `/workspaces/${slug}/roles`, icon: ShieldCheck },
    { title: 'Document Types', href: `/workspaces/${slug}/document-templates`, icon: FileText },
    { title: 'Settings', href: `/workspaces/${slug}/settings`, icon: Settings },
    { title: 'Support', href: `/workspaces/${slug}/support`, icon: LifeBuoy },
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

const REPO_NAV_COLLAPSED_KEY = 'repo-nav-collapsed';

// Vertical left rail with a clean expand/collapse toggle, remembered in localStorage:
//   • open (default): full width (w-56), labels shown.
//   • collapsed: icon-only (w-14), labels hidden — hover a row for its tooltip.
// Either way the rail STAYS put (no hover-peek) and its width pushes page content (the layout is a
// flex row). Sits under the global h-16 top header (sticky top-16).
export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const pathname = usePathname();
  const repoNav = getRepoNavigation(owner, repo);

  // Open by default; hydrate the saved preference after mount (SSR has no localStorage).
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    try { setCollapsed(window.localStorage.getItem(REPO_NAV_COLLAPSED_KEY) === '1'); } catch { /* ignore */ }
  }, []);
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(REPO_NAV_COLLAPSED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  const width = collapsed ? 'w-14' : 'w-56';

  // ONE in-flow flex child (no wrapper div, no absolute, no z-index): it reserves its width in the
  // layout's flex row, so changing the width PUSHES the content column (which is flex-1 min-w-0)
  // rather than overlaying it. Sticky keeps it visible while the page scrolls.
  return (
    <nav
      className={cn(
        'sticky top-16 flex h-[calc(100vh-4rem)] shrink-0 flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out',
        width,
      )}
    >
      {/* Repo header — a project switcher (dropdown) instead of static text */}
      <ProjectSwitcher owner={owner} repo={repo} variant="rail" expanded={!collapsed} />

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
              {!collapsed && <span className="whitespace-nowrap">{item.title}</span>}
            </Link>
          );
        })}
      </div>

      {/* Expand / collapse toggle */}
      <div className="shrink-0 border-t p-2">
        <button
          type="button"
          onClick={toggleCollapsed}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-pressed={!collapsed}
          className="flex w-full items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {collapsed ? <PanelLeftOpen className="h-5 w-5 shrink-0" /> : <PanelLeftClose className="h-5 w-5 shrink-0" />}
          {!collapsed && <span className="whitespace-nowrap">Collapse</span>}
        </button>
      </div>
    </nav>
  );
}

const APP_NAV_COLLAPSED_KEY = 'app-nav-collapsed';

// Top-level app navigation as a vertical left rail (the sections that used to live in the
// horizontal MainNav: Builder, Projects, Documents, …). Mirrors RepoNav exactly —
// collapsible (w-56 ↔ w-14, preference in localStorage), sits under the global h-16 header
// (sticky top-16), and is an in-flow flex child so its width PUSHES the page content.
export function AppNav() {
  const pathname = usePathname();
  const { user } = useCurrentUser();

  // Live unread @mention count for the Inbox badge (polls; fails silently).
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  // Platform superadmins get the cross-workspace AI stage config console.
  const items: NavItem[] = user?.isSuperadmin
    ? [...navigation, {
        title: 'Platform AI',
        href: '/admin/ai-config',
        icon: SlidersHorizontal,
        description: 'Platform-admin AI config across all workspaces (superadmin)',
      }]
    : navigation;

  // Open by default; hydrate the saved preference after mount (SSR has no localStorage).
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    try { setCollapsed(window.localStorage.getItem(APP_NAV_COLLAPSED_KEY) === '1'); } catch { /* ignore */ }
  }, []);
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(APP_NAV_COLLAPSED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  // Active workspace for the expandable "Workspace" group (atlas #530). Resolved like the Builder —
  // the remembered slug, else the workspace the user OWNS, else the first — and it shares the same
  // 'settings.workspaceSlug' key, so switching here and in the Builder stay in sync.
  const { data: wsData } = useQuery<{ workspaces: { slug: string; name?: string; owner_id?: string }[] }>({
    queryKey: ['workspaces-nav'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });
  const workspaces = wsData?.workspaces ?? [];
  const [activeWs, setActiveWs] = useState('');
  useEffect(() => {
    if (!workspaces.length || activeWs) return;
    let saved = '';
    try { saved = window.localStorage.getItem('settings.workspaceSlug') || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setActiveWs(pick.slug);
  }, [wsData, user?.id, activeWs]);
  const switchWs = (slug: string) => {
    setActiveWs(slug);
    try { window.localStorage.setItem('settings.workspaceSlug', slug); } catch { /* ignore */ }
  };
  // The Workspace group's own expand/collapse (remembered), independent of the rail collapse.
  const [wsOpen, setWsOpen] = useState(true);
  useEffect(() => { try { setWsOpen(window.localStorage.getItem('app-nav-ws-open') !== '0'); } catch { /* ignore */ } }, []);
  const toggleWs = () => setWsOpen((prev) => {
    const next = !prev;
    try { window.localStorage.setItem('app-nav-ws-open', next ? '1' : '0'); } catch { /* ignore */ }
    return next;
  });

  const width = collapsed ? 'w-14' : 'w-56';

  return (
    <nav
      className={cn(
        'sticky top-16 flex h-[calc(100vh-4rem)] shrink-0 flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out',
        width,
      )}
    >
      <div className="flex flex-1 flex-col gap-1 overflow-y-auto py-2">
        {items.map((item) => {
          // The "Workspace" entry is an expandable GROUP (atlas #530): a header (toggle + link +
          // active-workspace picker) with the curated workspace items nested beneath it. Collapsed
          // rail → just the Workspace icon (nested items hide).
          if (item.href === '/workspaces') {
            const wsActive = pathname.startsWith('/workspaces');
            return (
              <div key="workspace-group">
                <div className={cn(
                  'mx-2 flex items-center gap-1 rounded-md',
                  wsActive ? 'text-primary' : 'text-muted-foreground',
                )}>
                  {!collapsed && (
                    <button
                      type="button"
                      onClick={toggleWs}
                      title={wsOpen ? 'Collapse workspace' : 'Expand workspace'}
                      aria-expanded={wsOpen}
                      className="shrink-0 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      {wsOpen ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                    </button>
                  )}
                  <Link
                    href={activeWs ? `/workspaces/${activeWs}` : '/workspaces'}
                    title="Workspace"
                    className="flex flex-1 items-center gap-3 rounded-md px-[0.375rem] py-2 text-sm font-medium hover:bg-muted hover:text-foreground"
                  >
                    <Building2 className="h-5 w-5 shrink-0" />
                    {!collapsed && <span className="whitespace-nowrap">Workspace</span>}
                  </Link>
                </div>
                {!collapsed && wsOpen && activeWs && (
                  <div className="ml-5 mt-0.5 space-y-0.5 border-l pl-2">
                    {workspaces.length > 1 && (
                      <select
                        value={activeWs}
                        onChange={(e) => switchWs(e.target.value)}
                        title="Active workspace"
                        className="mb-1 ml-2 h-7 w-[calc(100%-1rem)] rounded-md border bg-background px-1.5 text-xs"
                      >
                        {workspaces.map((w) => <option key={w.slug} value={w.slug}>{w.name || w.slug}</option>)}
                      </select>
                    )}
                    {getWorkspaceRailItems(activeWs).map((sub) => {
                      const SubIcon = sub.icon;
                      const subActive = pathname.startsWith(sub.href);
                      return (
                        <Link
                          key={sub.href}
                          href={sub.href}
                          title={sub.title}
                          className={cn(
                            'flex items-center gap-2.5 rounded-md px-2 py-1.5 text-[13px] font-medium transition-colors hover:bg-muted',
                            subActive ? 'bg-muted text-primary' : 'text-muted-foreground hover:text-foreground',
                          )}
                        >
                          <SubIcon className="h-4 w-4 shrink-0" />
                          <span className="whitespace-nowrap">{sub.title}</span>
                        </Link>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          }
          const Icon = item.icon;
          const isActive = pathname === item.href ||
            (item.href !== '/' && pathname.startsWith(item.href));
          const showBadge = item.title === 'Inbox' && unread > 0;

          const className = cn(
            "mx-2 flex items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium transition-colors hover:bg-muted",
            isActive ? "bg-muted text-primary" : "text-muted-foreground hover:text-foreground"
          );

          const inner = (
            <>
              <span className="relative inline-flex shrink-0">
                <Icon className="h-5 w-5" />
                {showBadge && (
                  <span className="absolute -right-2 -top-2 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground">
                    {unread > 9 ? '9+' : unread}
                  </span>
                )}
              </span>
              {!collapsed && <span className="whitespace-nowrap">{item.title}</span>}
            </>
          );

          // The docs site is a separate app behind a rewrite — full navigation, no RSC transition.
          if (item.external) {
            return (
              <a key={item.href} href={item.href} title={item.title} className={className}>
                {inner}
              </a>
            );
          }

          return (
            <Link key={item.href} href={item.href} title={item.title} className={className}>
              {inner}
            </Link>
          );
        })}
      </div>

      {/* Expand / collapse toggle */}
      <div className="shrink-0 border-t p-2">
        <button
          type="button"
          onClick={toggleCollapsed}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-pressed={!collapsed}
          className="flex w-full items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {collapsed ? <PanelLeftOpen className="h-5 w-5 shrink-0" /> : <PanelLeftClose className="h-5 w-5 shrink-0" />}
          {!collapsed && <span className="whitespace-nowrap">Collapse</span>}
        </button>
      </div>
    </nav>
  );
}