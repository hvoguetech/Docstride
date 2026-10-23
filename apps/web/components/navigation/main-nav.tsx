'use client';

/**
 * The app's sidebars. Both are <SideMenu> fed from config/menus.tsx — this file only supplies the
 * live data (active workspace, counts, unread badge) and the header above the items.
 *
 *   AppNav  — main sidebar (app layout): workspace switcher, workspace pages, "Account" group
 *   RepoNav — project sidebar (project layout): project switcher, Plan / Track / Automate / More
 *   WorkspaceNav — the older horizontal workspace tab bar (kept for WorkspaceNavGate)
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { Building2, LifeBuoy } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { useCurrentUser } from '@/lib/use-current-user';
import { useVisibleMenu, isMenuItemActive } from '@/lib/menu-utils';
import { ROUTES } from '@/lib/routes';
import { cn } from '@/lib/utils';
import { getAppMenu, getProjectMenu, getWorkspaceMenuItems, type MenuItem } from '@/config/menus';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { SideMenu } from '@/components/navigation/side-menu';

// ── Main (app) sidebar ────────────────────────────────────────────────────────────────────────

// Shared with Builder / Documents: the workspace the user last worked in.
const ACTIVE_WS_KEY = 'settings.workspaceSlug';

export function AppNav() {
  const pathname = usePathname() || '';
  const { user } = useCurrentUser();

  // Live unread @mention count for the Inbox badge (polls; fails silently).
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  // Active workspace: remembered slug → the workspace the user OWNS → the first.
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
    try { saved = window.localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setActiveWs(pick.slug);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wsData, user?.id, activeWs]);
  const switchWs = (slug: string) => {
    setActiveWs(slug);
    try { window.localStorage.setItem(ACTIVE_WS_KEY, slug); } catch { /* ignore */ }
  };
  // Inside a /workspaces/{slug} URL, that slug is the live context — keep the sidebar in sync with the page.
  const pathWs = pathname.match(/^\/workspaces\/([^/]+)/)?.[1] ?? '';
  useEffect(() => {
    if (pathWs) switchWs(pathWs);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathWs]);
  const effectiveWs = pathWs || activeWs;
  const activeName = workspaces.find((w) => w.slug === effectiveWs)?.name || effectiveWs;
  const workspaceHref = effectiveWs ? ROUTES.workspace.root(effectiveWs) : ROUTES.workspaces;

  const menu = useMemo(() => getAppMenu({ workspaceSlug: effectiveWs || undefined }), [effectiveWs]);
  const sections = useVisibleMenu(menu);

  // Header: the workspace switcher (an icon with a tooltip when collapsed).
  const header = (collapsed: boolean) => (
    <div className="shrink-0 border-b p-2">
      {collapsed ? (
        <IconTooltip side="right" label={activeName || 'Workspace'}>
          <Link
            href={workspaceHref}
            aria-label={activeName || 'Workspace'}
            className="flex items-center justify-center rounded-md p-2 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <Building2 className="h-5 w-5 shrink-0" />
          </Link>
        </IconTooltip>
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
            <Link href={workspaceHref} className="truncate text-sm font-semibold hover:underline">
              {activeName || 'Workspace'}
            </Link>
          )}
        </div>
      )}
    </div>
  );

  return (
    <SideMenu
      variant="app"
      ariaLabel="Main"
      sections={sections}
      header={header}
      // v2: collapsed by default; a fresh key so earlier "expanded" choices don't override it.
      collapsedStorageKey="app-nav-collapsed-v2"
      defaultCollapsed
      badges={{ inbox: unread > 0 ? { count: unread, title: 'unread' } : undefined }}
    />
  );
}

// ── Project sidebar ───────────────────────────────────────────────────────────────────────────

export function RepoNav({ owner, repo }: { owner: string; repo: string }) {
  const menu = useMemo(() => getProjectMenu(owner, repo), [owner, repo]);
  const sections = useVisibleMenu(menu);

  // Live counts for the two busiest lists (hidden until loaded, or if a request fails). Specs
  // reuses the Specs page's own query key, so on that page it costs no extra request.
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

  return (
    <SideMenu
      variant="project"
      ariaLabel="Project"
      sections={sections}
      // Project switcher card (dropdown): initial, workspace, project name.
      header={(collapsed) => <ProjectSwitcher owner={owner} repo={repo} variant="rail" expanded={!collapsed} />}
      collapsedStorageKey="repo-nav-collapsed"
      sectionStorageKey={(key) => (key === 'more' ? 'repo-nav-more-open' : `repo-nav-${key}-open`)}
      counts={{ specs: docsData?.documents?.length, issues: openIssues?.total }}
      countTitles={{ specs: 'specs', issues: 'open issues' }}
    />
  );
}

// ── Horizontal workspace tabs (legacy) ────────────────────────────────────────────────────────

export function WorkspaceNav({ slug }: { slug: string }) {
  const pathname = usePathname() || '';
  // Role-aware: a user who is ONLY a support client of this workspace (not a member) sees just the
  // portal. Defaults to the full nav on any error so members are never under-served.
  const { data: access } = useQuery<{ is_staff: boolean; is_client: boolean }>({
    queryKey: ['support-access', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/support/access`),
    retry: false,
  });
  const clientOnly = !!access && access.is_client && !access.is_staff;
  const items: MenuItem[] = clientOnly
    ? [{ key: 'support', label: 'Support', icon: LifeBuoy, href: ROUTES.workspace.supportPortal(slug) }]
    : getWorkspaceMenuItems(slug);

  return (
    <nav className="flex items-center space-x-6 lg:space-x-8 border-b">
      <div className="flex items-center space-x-2 py-4">
        <Building2 className="h-5 w-5 text-muted-foreground" />
        <span className="font-semibold">{slug}</span>
      </div>
      <div className="flex items-center space-x-4 ml-8">
        {items.map((item) => {
          const Icon = item.icon;
          const isActive = isMenuItemActive(pathname, item);
          return (
            <Link
              key={item.href}
              href={item.href}
              className={cn(
                'flex items-center space-x-2 text-sm font-medium transition-colors hover:text-primary py-4 border-b-2 border-transparent',
                isActive ? 'text-primary border-primary' : 'text-muted-foreground',
              )}
            >
              <Icon className="h-4 w-4" />
              <span>{item.label}</span>
            </Link>
          );
        })}
      </div>
    </nav>
  );
}