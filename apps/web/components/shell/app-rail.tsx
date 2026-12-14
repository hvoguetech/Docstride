'use client';

/**
 * AppRail — the left navigation rail, "Nested Scope Stack" (Claude Design · Option A).
 *
 * The rail reads top-to-bottom as containment:
 *   • Brand (Docstride) + collapse toggle.
 *   • WORKSPACE band (sticky) — the workspace's constant surfaces: Dashboard · Inbox ·
 *     Repositories · Documents · Members & teams · Types. (Workspace switching + Workspace settings live in the account chip.)
 *   • A rule.
 *   • REPOSITORIES (the ONLY region that scrolls) — Linear-style collapsible repo rows, each
 *     expanding to its project-management surfaces.
 *   • ACCOUNT chip (sticky) — the signed-in user + current workspace; its menu carries workspace
 *     switching, Workspace settings and Sign out.
 *
 * Holds at 60px collapsed
 * (icons + the same nesting). Search / notifications / Ask live in the shell top bar. Follows the
 * theme. The rail derives active state from the pathname; collapse, workspaces and the
 * unread count are owned by AppShell and passed in.
 */

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Home, Inbox as InboxIcon, FileText, LayoutTemplate, Settings,
  ChevronsUpDown, PanelLeftClose, LogOut, Check, Plus, ArrowLeftRight, FolderGit2, ChevronRight, Users,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSeparator, DropdownMenuLabel,
  DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent, DropdownMenuPortal,
} from '@/components/ui/dropdown-menu';
import { logoutAction } from '@/lib/server-actions/auth';
import type { CurrentUser } from '@/lib/use-current-user';
import { NavIcon } from './nav-rail-icons';
import { AppearanceMenuSection } from './appearance-menu';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { isRepoRoute } from './app-sections';
import { openNewProject } from '@/lib/new-project-events';
import { useEffect, useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { getRepoNavigation } from '@/components/navigation/main-nav';
import { APP_NAME, DocstrideGlyph, DocstrideMark } from '@/components/brand/docstride-logo';

interface RailRepo { id: string; name: string; owner?: { username: string } | null }
const EXPANDED_REPOS_KEY = 'rail.expandedRepos';

export type RailSection = 'ask' | 'documents' | 'inbox' | 'settings' | null;
export interface RailWorkspace { slug: string; name?: string; owner_id?: string }

function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || name[0].toUpperCase();
}

function handleLogout() {
  try { localStorage.removeItem('authToken'); localStorage.removeItem('refreshToken'); } catch { /* ignore */ }
  void logoutAction();
}

// Nav-row styling. The design's active state is a SOLID indigo fill (not the subtle .rail-item
// tint, which two legacy navs still rely on), so rows are built from utilities here. Icons use
// currentColor, so they inherit the row's text colour (white when active, muted otherwise).
const ROW = 'flex items-center rounded-[9px] transition-colors';
const rowCls = (active: boolean, muted = false) =>
  cn(ROW, active
    ? 'bg-primary text-primary-foreground hover:bg-primary'
    : muted
      ? 'text-muted-foreground/60 hover:bg-muted hover:text-foreground'
      : 'text-muted-foreground hover:bg-muted hover:text-foreground');

export function AppRail({
  collapsed, onToggle, user,
  workspaces, activeWs, onSwitchWs,
  unread = 0,
}: {
  collapsed: boolean;
  onToggle: () => void;
  user: CurrentUser | null;
  workspaces: RailWorkspace[];
  activeWs: string;
  onSwitchWs: (slug: string) => void;
  unread?: number;   // unread Inbox count → badge on the Inbox row (shell owns the source)
}) {
  const pathname = usePathname();

  // ── repositories (Linear-style "Your teams") ──────────────────────────────
  // Each repo is a collapsible row whose children are its project-management surfaces (Issues, Board,
  // Releases…); the repo you're in auto-expands. This replaces the old per-repo second rail.
  const { data: reposResp } = useApiQuery<{ repositories: RailRepo[] }>(['rail-repos'], '/repos?limit=100');
  // A–Z by name (case-insensitive; owner breaks ties), so a project is always in the same place.
  const repos = (reposResp?.repositories ?? [])
    .filter((r) => r.owner?.username)
    .sort((a, b) =>
      a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true })
      || a.owner!.username.localeCompare(b.owner!.username, undefined, { sensitivity: 'base' }));
  const segs = pathname.split('/');
  const currentRepoKey = isRepoRoute(pathname) ? `${segs[1]}/${segs[2]}` : null;
  // Only ONE repo row is open at a time (accordion): opening a repo — or going into one of its
  // sections — closes the others, so the list doesn't pile up every repo's menu.
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const persist = (next: Set<string>) => {
    try { window.localStorage.setItem(EXPANDED_REPOS_KEY, JSON.stringify([...next])); } catch { /* ignore */ }
    return next;
  };
  useEffect(() => {
    try {
      const saved: string[] = JSON.parse(window.localStorage.getItem(EXPANDED_REPOS_KEY) || '[]');
      // Older saves may hold several open repos: keep the one you're in, else the last one opened.
      const keep = currentRepoKey ?? saved[saved.length - 1];
      setExpanded(persist(new Set(keep ? [keep] : [])));
    } catch { /* ignore */ }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Navigating into a repo opens its row and closes any other (Linear behaviour).
  useEffect(() => {
    if (currentRepoKey) {
      setExpanded((prev) => (prev.size === 1 && prev.has(currentRepoKey) ? prev : persist(new Set([currentRepoKey]))));
    }
  }, [currentRepoKey]);
  // The chevron: open this repo (closing the others), or close it.
  const toggleRepo = (key: string) => setExpanded((prev) => persist(prev.has(key) ? new Set() : new Set([key])));
  const subActive = (href: string) => pathname === href || pathname.startsWith(href + '/');

  const activeWsName = workspaces.find((w) => w.slug === activeWs)?.name || activeWs || 'Workspace';

  const userName = user?.username || 'Account';

  // ── workspace-scoped hrefs (constant surfaces) ────────────────────────────
  const docsHref = activeWs ? `/workspaces/${activeWs}/docs` : '/documents';
  const typesHref = activeWs ? `/workspaces/${activeWs}/types` : '/documents';

  type WsRow = { key: string; label: string; href: string; Icon: LucideIcon; active: boolean; muted?: boolean; badge?: number };
  const WORKSPACE_NAV: WsRow[] = [
    { key: 'dashboard', label: 'Dashboard', href: '/dashboard', Icon: Home, active: pathname === '/dashboard' },
    { key: 'inbox', label: 'Inbox', href: '/inbox', Icon: InboxIcon, active: pathname.startsWith('/inbox') || pathname.startsWith('/reviews') || pathname.startsWith('/fleet'), badge: unread },
    { key: 'repositories', label: 'Repositories', href: '/repositories', Icon: FolderGit2, active: pathname === '/repositories' || pathname.startsWith('/repositories/') },
    { key: 'documents', label: 'Documents', href: docsHref, Icon: FileText, active: pathname.startsWith('/documents') || /^\/workspaces\/[^/]+\/docs/.test(pathname) },
    // Manage the workspace's people and teams (the workspace Team page).
    ...(activeWs ? [{ key: 'team', label: 'Members & teams', href: `/workspaces/${activeWs}/team`, Icon: Users, active: /^\/workspaces\/[^/]+\/(team|access)(\/|$)/.test(pathname) }] : []),
    { key: 'types', label: 'Types', href: typesHref, Icon: LayoutTemplate, active: /^\/workspaces\/[^/]+\/(types|document-templates)/.test(pathname) },
  ];

  // ── account menu ──────────────────────────────────────────────────────────
  // The account chip (bottom) carries Appearance (theme + accent), workspace switching, Workspace
  // settings and Sign out.
  const AccountMenu = ({ children }: { children: React.ReactNode }) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      {/* 198px: starts at the chip (8px in) and ends just inside the side menu's right edge (208px rail). */}
      <DropdownMenuContent align="start" side="top" className="w-[198px]">
        {user && (
          <div className="px-2 py-1.5">
            <div className="truncate text-[13px] font-medium">{user.username}</div>
            <div className="truncate text-[11.5px] text-muted-foreground">{user.email}</div>
          </div>
        )}
        <DropdownMenuSeparator />
        <AppearanceMenuSection />
        <DropdownMenuSeparator />
        {/* Workspace switching is a nested dropdown (no inline workspace name — the chip already shows it). */}
        <DropdownMenuSub>
          <DropdownMenuSubTrigger className="text-[13px]">
            <ArrowLeftRight className="mr-2 h-3.5 w-3.5" /> Switch workspace
          </DropdownMenuSubTrigger>
          <DropdownMenuPortal>
            <DropdownMenuSubContent className="w-56">
              {workspaces.map((w) => (
                <DropdownMenuItem key={w.slug} onClick={() => onSwitchWs(w.slug)} className="justify-between gap-2">
                  <span className="truncate">{w.name || w.slug}</span>
                  {w.slug === activeWs && <Check className="h-4 w-4 shrink-0" />}
                </DropdownMenuItem>
              ))}
            </DropdownMenuSubContent>
          </DropdownMenuPortal>
        </DropdownMenuSub>
        <DropdownMenuItem asChild>
          <Link href="/settings" className="text-[13px]"><Settings className="mr-2 h-3.5 w-3.5" /> Settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem onClick={handleLogout} className="text-[13px]">
          <LogOut className="mr-2 h-3.5 w-3.5" /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  // ── Narrow (60px) — icons only, same nesting ──────────────────────────────
  // Every icon has a tooltip to its right (its name), which is also its accessible name.
  if (collapsed) {
    return (
      <TooltipProvider delayDuration={150}>
      <nav className="rail flex h-full w-[60px] shrink-0 flex-col items-center gap-1 py-3">
        <RailTip label="Expand navigation">
          <button onClick={onToggle} aria-label={`${APP_NAME} — expand navigation`}
            className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-[11px] bg-primary text-primary-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card">
            <DocstrideGlyph size={28} />
          </button>
        </RailTip>

        {/* Workspace surfaces (switch + settings live in the account chip) */}
        <div className="mt-1 flex shrink-0 flex-col items-center gap-1">
          {WORKSPACE_NAV.map(({ key, label, href, Icon, active, muted, badge }) => {
            const name = key === 'inbox' && !!badge && badge > 0 ? `${label} (${badge} unread)` : label;
            return (
              <RailTip key={key} label={name}>
                <Link href={href} aria-label={name} aria-current={active ? 'page' : undefined}
                  className={cn(rowCls(active, muted), 'nav-row relative h-10 w-10 justify-center')}>
                  <NavIcon nav={key} Fallback={Icon} className="h-[18px] w-[18px]" />
                  {key === 'inbox' && !!badge && badge > 0 && (
                    <span aria-hidden className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-primary ring-2 ring-card" />
                  )}
                </Link>
              </RailTip>
            );
          })}
        </div>

        <div className="my-1 h-px w-6 shrink-0 bg-border" />

        {/* The current repo's surfaces as icons (Repositories itself is in the workspace band above) */}
        <div className="flex min-h-0 flex-1 flex-col items-center gap-1 overflow-y-auto">
          {currentRepoKey && getRepoNavigation(segs[1], segs[2]).map((item) => (
            <RailTip key={item.href} label={`${segs[2]} · ${item.title}`}>
              <Link href={item.href} aria-label={`${segs[2]} · ${item.title}`}
                className={cn(rowCls(subActive(item.href)), 'nav-row h-9 w-9 justify-center')}>
                <item.icon className="h-[16px] w-[16px]" />
              </Link>
            </RailTip>
          ))}
        </div>

        <div className="my-1 h-px w-6 shrink-0 bg-border" />

        {/* Account chip — user + workspace control (switch · settings · sign out) */}
        <Tooltip>
          <AccountMenu>
            <TooltipTrigger asChild>
              <button aria-label={`${userName} · ${activeWsName} — account menu`}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary text-[10.5px] font-semibold text-primary-foreground outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-card">
                {initials(userName)}
              </button>
            </TooltipTrigger>
          </AccountMenu>
          <TooltipContent side="right" sideOffset={8}>{userName} · {activeWsName}</TooltipContent>
        </Tooltip>
      </nav>
      </TooltipProvider>
    );
  }

  // ── Wide (208px) — labels ─────────────────────────────────────────────────
  return (
    <nav className="rail flex h-full w-[208px] shrink-0 flex-col px-2 pb-2.5 pt-3">
      {/* Brand — the logo + name go to the Dashboard. */}
      <div className="flex shrink-0 items-center gap-2.5 px-0.5">
        <Link href="/dashboard" title="Go to Dashboard" aria-label={`${APP_NAME} — go to Dashboard`}
          className="flex min-w-0 flex-1 items-center gap-2.5 rounded-[9px] outline-none focus-visible:ring-2 focus-visible:ring-ring">
          <DocstrideMark size={30} />
          <span className="min-w-0 flex-1 truncate text-[15.5px] font-bold tracking-tight text-foreground">{APP_NAME}</span>
        </Link>
        <button onClick={onToggle} title="Collapse navigation"
          className="flex h-[30px] w-[30px] items-center justify-center rounded-[9px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
          <PanelLeftClose className="h-[17px] w-[17px]" />
        </button>
      </div>

      {/* WORKSPACE band — sticky constant surfaces (switch + settings live in the account chip) */}
      <div className="mt-3 flex shrink-0 flex-col gap-0.5">
        {WORKSPACE_NAV.map(({ key, label, href, Icon, active, muted, badge }) => (
          <Link key={key} href={href} className={cn(rowCls(active, muted), 'nav-row h-[34px] gap-3 px-2.5')}>
            <NavIcon nav={key} Fallback={Icon} className="h-[18px] w-[18px] shrink-0" />
            <span className="flex-1 truncate text-[13.5px] font-medium tracking-tight">{label}</span>
            {key === 'inbox' && !!badge && badge > 0 && (
              <span className={cn('flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1 text-[10px] font-bold',
                active ? 'bg-primary-foreground text-primary' : 'bg-primary text-primary-foreground')}>
                {badge > 9 ? '9+' : badge}
              </span>
            )}
          </Link>
        ))}
      </div>

      {/* rule */}
      <div className="mx-0.5 my-2 h-px shrink-0 bg-border" />

      {/* Scroll region: REPOSITORIES (Linear-style collapsible repo rows). */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      {/* REPOSITORIES — header links to the full list; each repo expands to its surfaces */}
      <div className="flex flex-col gap-0.5">
        <div className="flex items-center gap-1 px-1">
          <Link href="/repositories"
            className="flex-1 truncate rounded-md px-1.5 py-1 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground transition-colors hover:text-foreground">
            Repositories
          </Link>
          <button type="button" onClick={openNewProject} title="New project" aria-label="New project"
            className="flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
            <Plus className="h-3.5 w-3.5" />
          </button>
        </div>
        {repos.length === 0 ? (
          <p className="px-2.5 py-1 text-[11.5px] text-muted-foreground">No repositories yet.</p>
        ) : repos.map((r) => {
          const owner = r.owner!.username;
          const key = `${owner}/${r.name}`;
          const open = expanded.has(key);
          const isCurrent = key === currentRepoKey;
          return (
            <div key={r.id} className="flex flex-col gap-0.5">
              <button type="button" onClick={() => toggleRepo(key)} aria-expanded={open} title={key}
                className={cn(ROW, 'nav-row h-[32px] gap-2 px-2 text-left hover:bg-muted',
                  isCurrent ? 'text-foreground' : 'text-muted-foreground hover:text-foreground')}>
                <span className={cn('flex h-5 w-5 shrink-0 items-center justify-center rounded-[6px] text-[9.5px] font-bold',
                  isCurrent ? 'bg-primary text-primary-foreground' : 'bg-muted text-foreground/70')}>{initials(r.name)}</span>
                <span className="flex-1 truncate text-[13px] font-medium tracking-tight">{r.name}</span>
                <ChevronRight className={cn('h-3.5 w-3.5 shrink-0 transition-transform', open && 'rotate-90')} />
              </button>
              {open && (
                <div className="ml-[18px] flex flex-col gap-0.5 border-l border-border pl-2">
                  {getRepoNavigation(owner, r.name).map((item) => (
                    <Link key={item.href} href={item.href}
                      className={cn(rowCls(subActive(item.href)), 'nav-row h-[30px] gap-2.5 px-2')}>
                      <item.icon className="h-[15px] w-[15px] shrink-0" />
                      <span className="flex-1 truncate text-[13px] font-medium tracking-tight">{item.title}</span>
                    </Link>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
      </div>

      {/* rule above the account chip */}
      <div className="mx-0.5 mt-2 h-px shrink-0 bg-border" />

      {/* ACCOUNT chip — sticky; the rail's workspace control (switch · settings · sign out in its menu) */}
      <AccountMenu>
        <button className="mt-1.5 flex w-full shrink-0 items-center gap-2.5 rounded-[10px] px-2 py-2 text-left transition-colors hover:bg-muted">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground">{initials(userName)}</span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-medium text-foreground">{userName}</span>
            <span className="block truncate text-[10.5px] text-muted-foreground">{activeWsName}</span>
          </span>
          <ChevronsUpDown className="h-[13px] w-[13px] shrink-0 text-muted-foreground" />
        </button>
      </AccountMenu>
    </nav>
  );
}

/** A tooltip on the collapsed rail's icons: the item's name, shown to its right. */
function RailTip({ label, children }: { label: string; children: React.ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>{children}</TooltipTrigger>
      <TooltipContent side="right" sideOffset={8}>{label}</TooltipContent>
    </Tooltip>
  );
}
