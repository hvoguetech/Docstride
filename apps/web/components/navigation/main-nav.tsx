'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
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
  MoreHorizontal,
  ChevronUp,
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
    title: 'Migrate',
    href: '/migrate',
    icon: Rocket,
    description: 'Import an external repo (e.g. a Lovable app) into a project'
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
      title: 'Specs Board',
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
const REPO_NAV_MORE_OPEN_KEY = 'repo-nav-more-open';

// How the project rail groups getRepoNavigation()'s items, by route segment. Every item lands in
// exactly one place: a labelled section, the collapsible "More" list, or the footer. Anything new
// that isn't listed here falls into "More" so it can never silently disappear from the rail.
const REPO_NAV_SECTIONS: { label: string; segments: string[] }[] = [
  { label: 'Plan', segments: ['docs', 'specs', 'notes'] },
  { label: 'Track', segments: ['issues', 'board', 'groups', 'releases'] },
  { label: 'Automate', segments: ['agent', 'runs'] },
];
const REPO_NAV_MORE = ['directions', 'proposals', 'ci', 'rework', 'automations', 'prompts'];
const REPO_NAV_FOOTER = ['settings'];
// The footer's Settings is project-scoped; say so (workspace settings live in the app rail).
const REPO_NAV_LABELS: Record<string, string> = { settings: 'Project settings' };

type RepoRailItem = NavItem & { segment: string };

// Vertical left rail with a clean expand/collapse toggle, remembered in localStorage:
//   • open (default): full width (w-48) — section labels (Plan / Track / Automate), item labels
//     and live counts shown; "More" expands inline to the less-used pages.
//   • collapsed: icon-only (w-14) — sections become thin dividers; hover a row for its tooltip.
// Either way the rail STAYS put (no hover-peek) and its width pushes page content (the layout is a
// flex row). Sits under the global h-16 top header (sticky top-16).
export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const pathname = usePathname();
  const base = `/${owner}/${repo}`;

  const all: RepoRailItem[] = getRepoNavigation(owner, repo).map((item) => ({
    ...item,
    segment: item.href.slice(base.length + 1),
  }));
  const bySegment = new Map(all.map((item) => [item.segment, item]));
  const pick = (segments: string[]) =>
    segments.flatMap((s) => {
      const item = bySegment.get(s);
      return item ? [item] : [];
    });
  const placed = new Set([
    ...REPO_NAV_SECTIONS.flatMap((s) => s.segments),
    ...REPO_NAV_MORE,
    ...REPO_NAV_FOOTER,
  ]);
  const sections = REPO_NAV_SECTIONS.map((s) => ({ label: s.label, items: pick(s.segments) }));
  const moreItems = [...pick(REPO_NAV_MORE), ...all.filter((i) => !placed.has(i.segment))];
  const footerItems = pick(REPO_NAV_FOOTER);

  const isActive = (href: string) => pathname === href || pathname.startsWith(`${href}/`);
  const moreActive = moreItems.some((i) => isActive(i.href));

  // Live counts for the two busiest lists (hidden until loaded, or if a request fails). Specs
  // reuses the Specs page's own query key, so on that page it costs no extra request and stays in
  // sync after creates/deletes.
  const { data: docsData } = useApiQuery<{ documents?: unknown[] }>(
    queryKeys.docs.list(owner, repo),
    `/repos/${owner}/${repo}/documents`,
    { staleTime: 60_000 },
  );
  const { data: openIssues } = useApiQuery<{ total?: number }>(
    ['issues', owner, repo, 'open-count'],
    `/repos/${owner}/${repo}/issues?state=open&limit=1`,
    { staleTime: 60_000, retry: false },
  );
  const counts: Record<string, number | undefined> = {
    docs: docsData?.documents?.length,
    issues: openIssues?.total,
  };
  const countTitles: Record<string, string> = { docs: 'specs', issues: 'open issues' };

  // Open by default; hydrate the saved preferences after mount (SSR has no localStorage).
  const [collapsed, setCollapsed] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  useEffect(() => {
    try {
      setCollapsed(window.localStorage.getItem(REPO_NAV_COLLAPSED_KEY) === '1');
      if (window.localStorage.getItem(REPO_NAV_MORE_OPEN_KEY) === '1') setMoreOpen(true);
    } catch { /* ignore */ }
  }, []);
  // Landing on one of the "More" pages opens the list so the active row is visible.
  useEffect(() => {
    if (moreActive) setMoreOpen(true);
  }, [moreActive]);
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(REPO_NAV_COLLAPSED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });
  const toggleMore = () =>
    setMoreOpen((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(REPO_NAV_MORE_OPEN_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  const width = collapsed ? 'w-14' : 'w-48'; // 192px open (was 224px)

  const rowClass = (active: boolean) =>
    cn(
      'flex h-8 w-full items-center gap-2.5 rounded-md px-3 text-left text-sm transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring',
      active
        ? 'bg-accent font-medium text-foreground'
        : 'text-muted-foreground hover:bg-muted hover:text-foreground',
    );

  const renderItem = (item: RepoRailItem) => {
    const Icon = item.icon;
    const active = isActive(item.href);
    const label = REPO_NAV_LABELS[item.segment] ?? item.title;
    const count = counts[item.segment];
    const link = (
      <Link
        key={item.href}
        href={item.href}
        aria-label={collapsed ? label : undefined}
        aria-current={active ? 'page' : undefined}
        className={rowClass(active)}
      >
        <Icon className={cn('h-4 w-4 shrink-0', active && 'text-primary')} />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1 truncate">{label}</span>
            {count != null && (
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{count}</span>
            )}
          </>
        )}
      </Link>
    );
    // Labels are visible when open; when collapsed (icons only) the label shows as a tooltip.
    return collapsed ? (
      <IconTooltip
        key={item.href}
        side="right"
        label={count != null ? `${label} · ${count} ${countTitles[item.segment] ?? ''}`.trim() : label}
      >
        {link}
      </IconTooltip>
    ) : (
      link
    );
  };
  const tipWhenCollapsed = (label: string, el: React.ReactElement) =>
    collapsed ? <IconTooltip side="right" label={label}>{el}</IconTooltip> : el;

  // ONE in-flow flex child (no wrapper div, no absolute, no z-index): it reserves its width in the
  // layout's flex row, so changing the width PUSHES the content column (which is flex-1 min-w-0)
  // rather than overlaying it. Sticky keeps it visible while the page scrolls.
  return (
    <nav
      aria-label="Project"
      className={cn(
        'sticky top-16 flex h-[calc(100vh-4rem)] shrink-0 flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out',
        width,
      )}
    >
      {/* Project switcher card (dropdown): initial, workspace, project name */}
      <ProjectSwitcher owner={owner} repo={repo} variant="rail" expanded={!collapsed} />

      {/* Sections */}
      <div className="flex flex-1 flex-col overflow-y-auto overflow-x-hidden px-2 pb-2">
        {sections.map((section, i) => (
          <div key={section.label} role="group" aria-label={section.label} className="flex flex-col gap-0.5">
            {collapsed ? (
              i > 0 && <div className="mx-1 my-2 border-t" />
            ) : (
              <div
                className={cn(
                  'px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground',
                  i === 0 ? 'pt-2' : 'pt-4',
                )}
              >
                {section.label}
              </div>
            )}
            {section.items.map(renderItem)}
          </div>
        ))}

        {/* More — the less-used project pages, expandable inline */}
        {moreItems.length > 0 && (
          <div className="mt-0.5 flex flex-col gap-0.5">
            {tipWhenCollapsed(moreOpen ? 'Show fewer' : `More (${moreItems.length})`, <button
              type="button"
              onClick={toggleMore}
              aria-expanded={moreOpen}
              aria-controls="repo-nav-more"
              aria-label={moreOpen ? 'Show fewer' : `More (${moreItems.length})`}
              className={rowClass(false)}
            >
              <MoreHorizontal className="h-4 w-4 shrink-0" />
              {!collapsed && (
                <>
                  <span className="min-w-0 flex-1 truncate">More</span>
                  {moreOpen ? (
                    <ChevronUp className="h-3.5 w-3.5 shrink-0" />
                  ) : (
                    <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{moreItems.length}</span>
                  )}
                </>
              )}
            </button>)}
            {moreOpen && (
              <div
                id="repo-nav-more"
                className={cn('flex flex-col gap-0.5', !collapsed && 'ml-[1.25rem] border-l pl-1.5')}
              >
                {moreItems.map(renderItem)}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Footer: project settings + expand / collapse toggle */}
      <div className="flex shrink-0 flex-col gap-0.5 border-t p-2">
        {footerItems.map(renderItem)}
        {tipWhenCollapsed('Expand sidebar', <button
          type="button"
          onClick={toggleCollapsed}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-pressed={!collapsed}
          className={rowClass(false)}
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4 shrink-0" /> : <PanelLeftClose className="h-4 w-4 shrink-0" />}
          {!collapsed && <span className="truncate">Collapse</span>}
        </button>)}
      </div>
    </nav>
  );
}

// v2: the rail is now collapsed by default; a fresh key so earlier "expanded" choices don't override it.
const APP_NAV_COLLAPSED_KEY = 'app-nav-collapsed-v2';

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

  // Collapsed (icons only) by default; hydrate the saved preference after mount (SSR has no
  // localStorage). Hovering an icon shows its name as a tooltip.
  const [collapsed, setCollapsed] = useState(true);
  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(APP_NAV_COLLAPSED_KEY);
      setCollapsed(saved === null ? true : saved === '1');
    } catch { /* ignore */ }
  }, []);
  // Icons-only rail: show each item's name as a tooltip (labels are visible when expanded).
  const tip = (label: string, el: React.ReactElement, key?: string) =>
    collapsed ? <IconTooltip key={key} side="right" label={label}>{el}</IconTooltip> : el;
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(APP_NAV_COLLAPSED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  // Active workspace (shared 'settings.workspaceSlug' key — stays in sync with Builder/Documents).
  // Resolved: remembered slug → the workspace the user OWNS → the first.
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
  // Inside a /workspaces/{slug} URL, that slug is the live context — keep the rail in sync with the page.
  const pathWs = pathname.match(/^\/workspaces\/([^/]+)/)?.[1] ?? '';
  useEffect(() => {
    if (pathWs) switchWs(pathWs);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathWs]);
  const effectiveWs = pathWs || activeWs;
  const activeName = workspaces.find((w) => w.slug === effectiveWs)?.name || effectiveWs;

  // Rail zones: workspace-scoped pages (top) vs a cross-workspace "Account" section (bottom).
  // "Workspace" itself becomes the switcher, so it's dropped from the flat list.
  const wsTopHrefs = ['/builder', '/projects', '/documents', '/migrate'];
  const wsTop = navigation.filter((i) => wsTopHrefs.includes(i.href));
  const wsAdmin = effectiveWs ? getWorkspaceNavigation(effectiveWs) : [];
  const accountItems: NavItem[] = [
    ...navigation.filter((i) => i.href !== '/workspaces' && !wsTopHrefs.includes(i.href)),
    ...(user?.isSuperadmin
      ? [{ title: 'Platform AI', href: '/admin/ai-config', icon: SlidersHorizontal } as NavItem]
      : []),
  ];

  const width = collapsed ? 'w-14' : 'w-56';

  // One row renderer for the flat lists (handles the Inbox badge + external docs link).
  const renderLink = (item: NavItem) => {
    const Icon = item.icon;
    const isActive = pathname === item.href || (item.href !== '/' && pathname.startsWith(item.href));
    const showBadge = item.title === 'Inbox' && unread > 0;
    const className = cn(
      'mx-2 flex items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium transition-colors hover:bg-muted',
      isActive ? 'bg-muted text-primary' : 'text-muted-foreground hover:text-foreground',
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
    const label = showBadge ? `${item.title} · ${unread} unread` : item.title;
    if (item.external) {
      return tip(label, <a key={item.href} href={item.href} aria-label={collapsed ? label : undefined} className={className}>{inner}</a>, item.href);
    }
    return tip(label, <Link key={item.href} href={item.href} aria-label={collapsed ? label : undefined} className={className}>{inner}</Link>, item.href);
  };

  return (
    <nav
      className={cn(
        'sticky top-16 flex h-[calc(100vh-4rem)] shrink-0 flex-col overflow-hidden border-r bg-background transition-[width] duration-200 ease-out',
        width,
      )}
    >
      {/* Workspace switcher */}
      <div className="shrink-0 border-b p-2">
        {collapsed ? (
          tip(activeName || 'Workspace', (
            <Link
              href={effectiveWs ? `/workspaces/${effectiveWs}` : '/workspaces'}
              aria-label={activeName || 'Workspace'}
              className="flex items-center justify-center rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground"
            >
              <Building2 className="h-5 w-5 shrink-0" />
            </Link>
          ))
        ) : (
          <div className="flex items-center gap-2 px-1">
            <Building2 className="h-5 w-5 shrink-0 text-muted-foreground" />
            {workspaces.length > 1 ? (
              <select
                value={effectiveWs}
                onChange={(e) => switchWs(e.target.value)}
                title="Switch workspace"
                className="h-8 w-full min-w-0 rounded-md border bg-background px-1.5 text-sm font-semibold"
              >
                {workspaces.map((w) => <option key={w.slug} value={w.slug}>{w.name || w.slug}</option>)}
              </select>
            ) : (
              <Link
                href={effectiveWs ? `/workspaces/${effectiveWs}` : '/workspaces'}
                className="truncate text-sm font-semibold hover:underline"
              >
                {activeName || 'Workspace'}
              </Link>
            )}
          </div>
        )}
      </div>

      {/* Scrollable nav: workspace pages, then a cross-workspace Account section */}
      <div className="flex flex-1 flex-col overflow-y-auto py-2">
        <div className="flex flex-col gap-1">
          {wsTop.map(renderLink)}
          {wsAdmin.map((item) => {
            const Icon = item.icon;
            const isActive = pathname === item.href || pathname.startsWith(item.href);
            return tip(item.title, (
              <Link
                key={item.href}
                href={item.href}
                aria-label={collapsed ? item.title : undefined}
                className={cn(
                  'mx-2 flex items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium transition-colors hover:bg-muted',
                  isActive ? 'bg-muted text-primary' : 'text-muted-foreground hover:text-foreground',
                )}
              >
                <Icon className="h-5 w-5 shrink-0" />
                {!collapsed && <span className="whitespace-nowrap">{item.title}</span>}
              </Link>
            ), item.href);
          })}
        </div>

        <div className="mt-4 flex flex-col gap-1 border-t pt-3">
          {!collapsed && (
            <span className="mx-3 mb-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground/60">
              Account
            </span>
          )}
          {accountItems.map(renderLink)}
        </div>
      </div>

      {/* Expand / collapse toggle */}
      <div className="shrink-0 border-t p-2">
        {tip('Expand sidebar', (
          <button
            type="button"
            onClick={toggleCollapsed}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-pressed={!collapsed}
            className="flex w-full items-center gap-3 rounded-md px-[0.625rem] py-2 text-sm font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            {collapsed ? <PanelLeftOpen className="h-5 w-5 shrink-0" /> : <PanelLeftClose className="h-5 w-5 shrink-0" />}
            {!collapsed && <span className="whitespace-nowrap">Collapse</span>}
          </button>
        ))}
      </div>
    </nav>
  );
}