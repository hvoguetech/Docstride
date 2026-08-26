'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { SettingsOverlay, type SettingsGroup } from '@/components/navigation/settings-overlay';
import {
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
  User,
  HelpCircle,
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
    title: 'Products',
    href: '/products',
    icon: Boxes,
    description: 'Your products — specs, projects & docs hang off each one'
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
      title: 'Milestones',
      href: `/${owner}/${repo}/milestones`,
      icon: Target
    },
    {
      title: 'Runs',
      href: `/${owner}/${repo}/runs`,
      icon: Activity
    },
    // 'Governance' moved into the workspace nav — governance is workspace-scoped now (proposals/decisions
    // per workspace, atlas #644). The repo /governance URL still resolves for repo-scoped directions.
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
    // 'Prompts' (spec-quality prompt overrides) is intentionally NOT a top-level rail item:
    // the per-spec Spec Quality panel already edits these inline. The standalone console is a
    // power-user surface still reachable directly at /[owner]/[repo]/prompts (link it from a
    // repo Settings page once that exists).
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
      }, {
        title: 'Business profiles',
        href: '/admin/business-profiles',
        icon: Building2,
        description: 'Pre-populate any workspace’s business profile (superadmin)',
      }]
    : navigation;

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8">
      {items.map((item) => {
        const Icon = item.icon;
        const isActive = pathname === item.href ||
          (item.href !== '/' && pathname.startsWith(item.href));

        const className = cn(
          "flex items-center space-x-2 text-[13px] font-medium transition-colors hover:text-primary",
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
      title: 'Products',
      href: `/workspaces/${slug}/products`,
      icon: Boxes,
    },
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
    // Pipelines (in-app orchestration) is deprecated in favor of external crews bound via Commands
    // + scoped keys. Nav entry hidden; the /pipelines route still resolves for anyone mid-flow.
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
      // Governance = the merged quality & governance surface: Decide · Decisions · Glossary (atlas #629).
      title: 'Governance',
      href: `/workspaces/${slug}/governance`,
      icon: Compass,
    },
    {
      // Document-approval runs — the human inbox mirroring the agent's MCP queue (atlas #681).
      title: 'Approvals',
      href: `/workspaces/${slug}/approvals`,
      icon: ShieldCheck,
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
    // Pipelines (in-app orchestration) deprecated in favor of external crews (Commands + scoped keys).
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
                "flex items-center space-x-2 text-[13px] font-medium transition-colors hover:text-primary py-4 border-b-2 border-transparent",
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
        'sticky top-16 h-[calc(100vh-4rem)] shrink-0 py-2 transition-[width] duration-200 ease-out',
        width,
      )}
    >
      <div className="panel flex h-full flex-col overflow-hidden">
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
                "mx-2 flex items-center gap-2.5 rounded-md px-[0.625rem] py-1.5 text-[13px] font-medium transition-colors hover:bg-muted",
                isActive ? "bg-accent text-primary font-semibold" : "text-muted-foreground hover:text-foreground"
              )}
            >
              <Icon className="h-4 w-4 shrink-0" />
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
          className="flex w-full items-center gap-2.5 rounded-md px-[0.625rem] py-1.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4 shrink-0" /> : <PanelLeftClose className="h-4 w-4 shrink-0" />}
          {!collapsed && <span className="whitespace-nowrap">Collapse</span>}
        </button>
      </div>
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

  // Open by default; hydrate the saved preference after mount (SSR has no localStorage).
  const [collapsed, setCollapsed] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);   // gear → SettingsOverlay
  useEffect(() => {
    try { setCollapsed(window.localStorage.getItem(APP_NAV_COLLAPSED_KEY) === '1'); } catch { /* ignore */ }
  }, []);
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

  // Primary rail = the few day-to-day surfaces. Everything else (workspace admin + occasional tools)
  // lives in the gear-triggered SettingsOverlay, grouped Personal · Workspace · More — so the rail
  // stays uncluttered. "Workspace" itself is the switcher, so it's dropped from the flat list.
  const primaryHrefs = ['/builder', '/products', '/documents', '/inbox'];
  // Products is workspace-scoped — point it straight at the active workspace's products (keeps the
  // rail highlight + skips the /products resolver hop). Falls back to the resolver route pre-load.
  const primary = navigation
    .filter((i) => primaryHrefs.includes(i.href))
    .map((i) => (i.href === '/products' && effectiveWs ? { ...i, href: `/workspaces/${effectiveWs}/products` } : i));
  // Workspace "Settings" is dropped from the overlay — it re-exports the same screen as Personal ›
  // Preferences (/settings), so it's a redundant entry point here. "Products" is dropped too: it's a
  // primary-rail surface (above), so showing it again in the gear overlay is redundant.
  const wsAdmin = effectiveWs
    ? getWorkspaceNavigation(effectiveWs).filter((i) => !i.href.endsWith('/settings') && !i.href.endsWith('/products'))
    : [];
  // Fleet and Migrate are hidden from the overlay (occasional tools, de-cluttered out).
  const moreItems: NavItem[] = [
    ...navigation.filter((i) => ['/reviews'].includes(i.href)),
    ...(user?.isSuperadmin
      ? [{ title: 'Platform AI', href: '/admin/ai-config', icon: SlidersHorizontal } as NavItem,
         { title: 'Business profiles', href: '/admin/business-profiles', icon: Building2 } as NavItem]
      : []),
  ];
  const settingsGroups: SettingsGroup[] = [
    { label: 'Personal', items: [{ title: 'Preferences', href: '/settings', icon: User }] },
    ...(effectiveWs ? [{ label: activeName || 'Workspace', items: wsAdmin }] : []),
    ...(moreItems.length ? [{ label: 'More', items: moreItems }] : []),
  ];

  const width = collapsed ? 'w-14' : 'w-56';

  // One row renderer for the flat lists (handles the Inbox badge + external docs link).
  const renderLink = (item: NavItem) => {
    const Icon = item.icon;
    const isActive = pathname === item.href || (item.href !== '/' && pathname.startsWith(item.href));
    const showBadge = item.title === 'Inbox' && unread > 0;
    const className = cn(
      'mx-2 flex items-center gap-2.5 rounded-md px-[0.625rem] py-1.5 text-[13px] font-medium transition-colors hover:bg-muted',
      isActive ? 'bg-accent text-primary font-semibold' : 'text-muted-foreground hover:text-foreground',
    );
    const inner = (
      <>
        <span className="relative inline-flex shrink-0">
          <Icon className="h-4 w-4" />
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
      return <a key={item.href} href={item.href} title={item.title} className={className}>{inner}</a>;
    }
    return <Link key={item.href} href={item.href} title={item.title} className={className}>{inner}</Link>;
  };

  return (
    <>
    <nav
      className={cn(
        'sticky top-16 h-[calc(100vh-4rem)] shrink-0 py-2 transition-[width] duration-200 ease-out',
        width,
      )}
    >
      <div className="panel flex h-full flex-col overflow-hidden">
      {/* Workspace switcher */}
      <div className="shrink-0 border-b p-2">
        {collapsed ? (
          <Link
            href={effectiveWs ? `/workspaces/${effectiveWs}` : '/workspaces'}
            title={activeName || 'Workspace'}
            className="flex items-center justify-center rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <Building2 className="h-4 w-4 shrink-0" />
          </Link>
        ) : (
          <div className="flex items-center gap-2 px-1">
            <Building2 className="h-4 w-4 shrink-0 text-muted-foreground" />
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

      {/* Scrollable nav — the primary surfaces only; workspace admin + tools live behind the gear. */}
      <div className="flex flex-1 flex-col overflow-y-auto py-2">
        <div className="flex flex-col gap-1">
          {primary.map(renderLink)}
        </div>
      </div>

      {/* Bottom: Settings (gear) opens the overlay · Docs · collapse. */}
      <div className="shrink-0 space-y-1 border-t p-2">
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSettingsOpen(true)}
            title="Settings"
            className="flex flex-1 items-center gap-2.5 rounded-md px-[0.625rem] py-1.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
          >
            <Settings className="h-4 w-4 shrink-0" />
            {!collapsed && <span className="whitespace-nowrap">Settings</span>}
          </button>
          {!collapsed && (
            <a
              href="/user-guide.html"
              title="Docs &amp; help"
              className="rounded-md p-2 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <HelpCircle className="h-4 w-4" />
            </a>
          )}
        </div>
        <button
          type="button"
          onClick={toggleCollapsed}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-pressed={!collapsed}
          className="flex w-full items-center gap-2.5 rounded-md px-[0.625rem] py-1.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4 shrink-0" /> : <PanelLeftClose className="h-4 w-4 shrink-0" />}
          {!collapsed && <span className="whitespace-nowrap">Collapse</span>}
        </button>
      </div>
      </div>
    </nav>
    <SettingsOverlay open={settingsOpen} onClose={() => setSettingsOpen(false)} groups={settingsGroups} />
    </>
  );
}