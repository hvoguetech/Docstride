'use client';

/**
 * AppRail — the redesign's full-height left navigation rail.
 *
 * Follows the theme (light surface in light mode, dark in dark mode), collapsible between
 * wide (238px, labels) and narrow (60px, icons only). Holds the workspace switcher, the four
 * primary surfaces (Ask · Products · Documents · Inbox), and a bottom cluster (Search ⌘K ·
 * Settings · the current user). State (active section, workspace, collapse) is owned by
 * AppShell and passed in, so the rail stays presentational.
 */

import Link from 'next/link';
import {
  Sparkles, Boxes, FileText, Inbox as InboxIcon, Search, Settings,
  ChevronsUpDown, PanelLeftClose, LogOut, Sun, Moon, Monitor, Check,
} from 'lucide-react';
import { useTheme } from 'next-themes';
import { cn } from '@/lib/utils';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSeparator, DropdownMenuLabel,
} from '@/components/ui/dropdown-menu';
import { logoutAction } from '@/lib/server-actions/auth';
import type { CurrentUser } from '@/lib/use-current-user';

export type RailSection = 'ask' | 'products' | 'documents' | 'inbox' | 'settings' | null;
export interface RailWorkspace { slug: string; name?: string; owner_id?: string }

const NAV: { key: Exclude<RailSection, 'settings' | null>; label: string; href: string; Icon: typeof Sparkles }[] = [
  { key: 'ask', label: 'Ask', href: '/builder', Icon: Sparkles },
  { key: 'products', label: 'Products', href: '/products', Icon: Boxes },
  { key: 'documents', label: 'Documents', href: '/documents', Icon: FileText },
  { key: 'inbox', label: 'Inbox', href: '/inbox', Icon: InboxIcon },
];

function initials(name?: string) {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || name[0].toUpperCase();
}

function handleLogout() {
  try { localStorage.removeItem('authToken'); localStorage.removeItem('refreshToken'); } catch { /* ignore */ }
  void logoutAction();
}

export function AppRail({
  collapsed, onToggle, active, user, unread,
  workspaces, activeWs, onSwitchWs, onOpenSearch,
}: {
  collapsed: boolean;
  onToggle: () => void;
  active: RailSection;
  user: CurrentUser | null;
  unread: number;
  workspaces: RailWorkspace[];
  activeWs: string;
  onSwitchWs: (slug: string) => void;
  onOpenSearch: () => void;
}) {
  const activeName = workspaces.find((w) => w.slug === activeWs)?.name || activeWs || 'Workspace';

  const WorkspaceMenu = ({ children }: { children: React.ReactNode }) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">
          Switch workspace
        </DropdownMenuLabel>
        {workspaces.map((w) => (
          <DropdownMenuItem key={w.slug} onClick={() => onSwitchWs(w.slug)} className="justify-between gap-2">
            <span className="truncate">{w.name || w.slug}</span>
            {w.slug === activeWs && <Check className="h-4 w-4 shrink-0" />}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/workspaces">All workspaces</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const UserMenu = ({ children }: { children: React.ReactNode }) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-56">
        {user && (
          <>
            <div className="px-2 py-1.5">
              <div className="truncate text-sm font-medium">{user.username}</div>
              <div className="truncate text-xs text-muted-foreground">{user.email}</div>
            </div>
            <DropdownMenuSeparator />
          </>
        )}
        <DropdownMenuItem asChild>
          <Link href="/settings"><Settings className="mr-2 h-4 w-4" /> Settings</Link>
        </DropdownMenuItem>
        <AppearanceItems />
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={handleLogout}>
          <LogOut className="mr-2 h-4 w-4" /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const Logo = ({ size = 34, text = 15 }: { size?: number; text?: number }) => (
    <span
      className="flex shrink-0 items-center justify-center rounded-[10px] bg-primary font-bold tracking-tight text-primary-foreground"
      style={{ width: size, height: size, fontSize: text }}
    >
      R
    </span>
  );

  // ── Narrow (60px) — icons only ───────────────────────────────────────────
  if (collapsed) {
    return (
      <nav className="rail flex w-[60px] shrink-0 flex-col items-center gap-1 py-2.5">
        <button onClick={onToggle} title="Expand navigation" className="rounded-[11px]">
          <Logo size={38} text={16} />
        </button>
        <WorkspaceMenu>
          <button
            title={`${activeName} — switch workspace`}
            className="mt-1.5 flex h-[26px] w-[26px] items-center justify-center rounded-lg bg-primary/10 text-[10px] font-bold text-primary"
          >
            {initials(activeName)}
          </button>
        </WorkspaceMenu>
        <div className="my-1.5 h-px w-6 bg-border" />
        {NAV.map(({ key, label, href, Icon }) => (
          <Link
            key={key}
            href={href}
            title={label}
            className={cn('rail-item relative h-10 w-10 justify-center', active === key && 'active')}
          >
            <Icon className="rail-ico h-[19px] w-[19px]" />
            {key === 'inbox' && unread > 0 && (
              <span className="absolute right-1.5 top-1.5 flex h-[15px] min-w-[15px] items-center justify-center rounded-full bg-primary px-1 text-[9.5px] font-bold text-primary-foreground ring-2 ring-card">
                {unread > 9 ? '9+' : unread}
              </span>
            )}
          </Link>
        ))}
        <div className="mt-auto flex flex-col items-center gap-1">
          <button onClick={onOpenSearch} title="Search — ⌘K" className="rail-item h-10 w-10 justify-center">
            <Search className="rail-ico h-[18px] w-[18px]" />
          </button>
          <Link href="/settings" title="Settings" className={cn('rail-item h-10 w-10 justify-center', active === 'settings' && 'active')}>
            <Settings className="rail-ico h-[18px] w-[18px]" />
          </Link>
          <UserMenu>
            <button title={user?.username || 'Account'} className="mt-1 flex h-8 w-8 items-center justify-center rounded-full bg-muted text-[12px] font-semibold text-foreground">
              {initials(user?.username)}
            </button>
          </UserMenu>
        </div>
      </nav>
    );
  }

  // ── Wide (238px) — labels ────────────────────────────────────────────────
  return (
    <nav className="rail flex w-[238px] shrink-0 flex-col gap-0.5 px-2.5 pb-3 pt-2.5">
      <div className="flex items-center gap-2.5 px-0.5">
        <Logo />
        <span className="min-w-0 flex-1 truncate text-[15.5px] font-bold tracking-tight text-foreground">Ramanaos</span>
        <button onClick={onToggle} title="Collapse navigation" className="rail-item h-[30px] w-[30px] justify-center">
          <PanelLeftClose className="h-[17px] w-[17px] text-muted-foreground" />
        </button>
      </div>

      <WorkspaceMenu>
        <button className="mt-2.5 flex w-full items-center gap-2.5 rounded-[11px] bg-muted/50 px-2.5 py-[7px] text-left hover:bg-muted">
          <span className="flex h-[26px] w-[26px] shrink-0 items-center justify-center rounded-lg bg-primary/10 text-[10.5px] font-bold text-primary">
            {initials(activeName)}
          </span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-[13px] font-semibold tracking-tight text-foreground">{activeName}</span>
            <span className="block truncate text-[10.5px] text-muted-foreground">Workspace</span>
          </span>
          <ChevronsUpDown className="h-[13px] w-[13px] shrink-0 text-muted-foreground" />
        </button>
      </WorkspaceMenu>

      <div className="mx-0.5 my-[10px] h-px bg-border" />

      {NAV.map(({ key, label, href, Icon }) => (
        <Link key={key} href={href} className={cn('rail-item h-[38px] gap-[11px] px-2.5', active === key && 'active')}>
          <Icon className="rail-ico h-[18px] w-[18px] shrink-0" />
          <span className="flex-1 text-[13.5px] font-medium tracking-tight">{label}</span>
          {key === 'inbox' && unread > 0 && (
            <span className="flex h-[19px] min-w-[19px] items-center justify-center rounded-full bg-primary px-1.5 text-[10px] font-bold text-primary-foreground">
              {unread > 9 ? '9+' : unread}
            </span>
          )}
        </Link>
      ))}

      <div className="mt-auto flex flex-col gap-0.5">
        <button onClick={onOpenSearch} className="rail-item h-9 gap-[11px] px-2.5">
          <Search className="h-[17px] w-[17px] shrink-0 text-muted-foreground" />
          <span className="flex-1 text-[13px] font-medium">Search</span>
          <span className="font-mono text-[10px] text-muted-foreground">⌘K</span>
        </button>
        <Link href="/settings" className={cn('rail-item h-9 gap-[11px] px-2.5', active === 'settings' && 'active')}>
          <Settings className="rail-ico h-[17px] w-[17px] shrink-0" />
          <span className="flex-1 text-[13px] font-medium">Settings</span>
        </Link>
        <UserMenu>
          <button className="mt-1 flex items-center gap-2.5 rounded-[10px] px-2.5 py-2 text-left hover:bg-muted">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-muted text-[11px] font-semibold text-foreground">
              {initials(user?.username)}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[12.5px] font-medium text-foreground">{user?.username || 'Account'}</span>
              <span className="block truncate text-[10.5px] text-muted-foreground">{user?.email || ''}</span>
            </span>
          </button>
        </UserMenu>
      </div>
    </nav>
  );
}

/** Light/Dark/System mode items for the user menu (preserves the old ThemeToggle behavior). */
function AppearanceItems() {
  const { theme, setTheme } = useTheme();
  const modes = [
    { v: 'light', label: 'Light', Icon: Sun },
    { v: 'dark', label: 'Dark', Icon: Moon },
    { v: 'system', label: 'System', Icon: Monitor },
  ] as const;
  return (
    <>
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Appearance</DropdownMenuLabel>
      {modes.map((m) => (
        <DropdownMenuItem key={m.v} onClick={() => setTheme(m.v)} className="justify-between">
          <span className="flex items-center"><m.Icon className="mr-2 h-4 w-4" /> {m.label}</span>
          {theme === m.v && <Check className="h-4 w-4" />}
        </DropdownMenuItem>
      ))}
    </>
  );
}
