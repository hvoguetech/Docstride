'use client';

/**
 * AppRail — the left navigation rail, "Nested Scope Stack" (Claude Design · Option A).
 *
 * The rail reads top-to-bottom as containment:
 *   • Brand (Ramanaos) + collapse toggle.
 *   • WORKSPACE band (sticky) — the workspace's constant surfaces: Dashboard · Inbox ·
 *     Documents · Types. (Workspace switching + Workspace settings live in the account chip.)
 *   • A rule.
 *   • PRODUCT band (nested: inset with a 2px accent bar + tint; the ONLY region that scrolls) —
 *     the product chip (switcher) then its tabs: Overview · Specs · Knowledge · Activity ·
 *     Product settings. Degrades to a "New product" invite (no products) or a dashed
 *     "Choose a product" chip (none selected) — never a disabled row.
 *   • ACCOUNT chip (sticky) — the signed-in user + current workspace; its menu carries workspace
 *     switching, Workspace settings and Sign out.
 *
 * Avatars encode scope: product = ringed circle, account = circle. Holds at 60px collapsed
 * (icons + the same nesting). Search / notifications / Ask live in the shell top bar. Follows the
 * theme. The rail derives active state from the pathname; collapse, workspaces, products and the
 * unread count are owned by AppShell and passed in.
 */

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Home, Inbox as InboxIcon, FileText, LayoutTemplate, Settings,
  LayoutGrid, ScrollText, BookOpen, Activity as ActivityIcon,
  ChevronsUpDown, PanelLeftClose, LogOut, Check, Plus, ArrowLeftRight, FolderGit2, ChevronRight,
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
import { isRepoRoute } from './app-sections';
import { useEffect, useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { getRepoNavigation } from '@/components/navigation/main-nav';

interface RailRepo { id: string; name: string; owner?: { username: string } | null }
const EXPANDED_REPOS_KEY = 'rail.expandedRepos';

export type RailSection = 'ask' | 'products' | 'documents' | 'inbox' | 'settings' | null;
export interface RailWorkspace { slug: string; name?: string; owner_id?: string }
export interface RailProduct { id: string; name: string; slug?: string }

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
  products, activeProduct, onSwitchProduct,
  unread = 0,
}: {
  collapsed: boolean;
  onToggle: () => void;
  user: CurrentUser | null;
  workspaces: RailWorkspace[];
  activeWs: string;
  onSwitchWs: (slug: string) => void;
  products: RailProduct[];
  activeProduct: string;
  onSwitchProduct: (id: string) => void;
  unread?: number;   // unread Inbox count → badge on the Inbox row (shell owns the source)
}) {
  const pathname = usePathname();

  // ── repositories (Linear-style "Your teams") ──────────────────────────────
  // Each repo is a collapsible row whose children are its project-management surfaces (Issues, Board,
  // Releases…); the repo you're in auto-expands. This replaces the old per-repo second rail.
  const { data: reposResp } = useApiQuery<{ repositories: RailRepo[] }>(['rail-repos'], '/repos?limit=100');
  const repos = (reposResp?.repositories ?? []).filter((r) => r.owner?.username);
  const segs = pathname.split('/');
  const currentRepoKey = isRepoRoute(pathname) ? `${segs[1]}/${segs[2]}` : null;
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  useEffect(() => {
    try { setExpanded(new Set(JSON.parse(window.localStorage.getItem(EXPANDED_REPOS_KEY) || '[]'))); } catch { /* ignore */ }
  }, []);
  const persist = (next: Set<string>) => {
    try { window.localStorage.setItem(EXPANDED_REPOS_KEY, JSON.stringify([...next])); } catch { /* ignore */ }
    return next;
  };
  // Navigating into a repo opens its row (Linear behaviour); it stays open until collapsed.
  useEffect(() => {
    if (currentRepoKey) setExpanded((prev) => (prev.has(currentRepoKey) ? prev : persist(new Set(prev).add(currentRepoKey))));
  }, [currentRepoKey]);
  const toggleRepo = (key: string) => setExpanded((prev) => {
    const next = new Set(prev);
    if (next.has(key)) next.delete(key); else next.add(key);
    return persist(next);
  });
  const subActive = (href: string) => pathname === href || pathname.startsWith(href + '/');

  const activeWsName = workspaces.find((w) => w.slug === activeWs)?.name || activeWs || 'Workspace';
  const currentProduct = products.find((p) => p.id === activeProduct) || null;
  const userName = user?.username || 'Account';

  // ── workspace-scoped hrefs (constant surfaces) ────────────────────────────
  const docsHref = activeWs ? `/workspaces/${activeWs}/docs` : '/documents';
  const typesHref = activeWs ? `/workspaces/${activeWs}/types` : '/documents';

  type WsRow = { key: string; label: string; href: string; Icon: LucideIcon; active: boolean; muted?: boolean; badge?: number };
  const WORKSPACE_NAV: WsRow[] = [
    { key: 'dashboard', label: 'Dashboard', href: '/dashboard', Icon: Home, active: pathname === '/dashboard' },
    { key: 'inbox', label: 'Inbox', href: '/inbox', Icon: InboxIcon, active: pathname.startsWith('/inbox') || pathname.startsWith('/reviews'), badge: unread },
    { key: 'documents', label: 'Documents', href: docsHref, Icon: FileText, active: pathname.startsWith('/documents') || /^\/workspaces\/[^/]+\/docs/.test(pathname) },
    { key: 'types', label: 'Types', href: typesHref, Icon: LayoutTemplate, active: /^\/workspaces\/[^/]+\/(types|document-templates)/.test(pathname) },
  ];

  const productBase = activeWs && activeProduct ? `/workspaces/${activeWs}/products/${activeProduct}` : '';
  const tabActive = (seg: string) => !!productBase && (seg === '' ? pathname === productBase : pathname.startsWith(productBase + seg));
  const PRODUCT_TABS: { key: string; label: string; seg: string; Icon: LucideIcon; muted?: boolean }[] = [
    { key: 'overview', label: 'Overview', seg: '', Icon: LayoutGrid },
    { key: 'specs', label: 'Specs', seg: '/specs', Icon: ScrollText },
    { key: 'knowledge', label: 'Knowledge', seg: '/knowledge', Icon: BookOpen },
    { key: 'activity', label: 'Activity', seg: '/activity', Icon: ActivityIcon },
    { key: 'psettings', label: 'Product settings', seg: '/settings', Icon: Settings, muted: true },
  ];

  // ── switchers ─────────────────────────────────────────────────────────────
  // The product chip is a switcher; the account chip (bottom) carries workspace switching,
  // Workspace settings and Sign out. (Workspace-scope switching was consolidated here.)
  const ProductPicker = ({ children }: { children: React.ReactNode }) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-60">
        <DropdownMenuLabel className="text-[11px] uppercase tracking-wide text-muted-foreground">Switch product</DropdownMenuLabel>
        {products.length === 0 && <div className="px-2 py-1.5 text-[12px] text-muted-foreground">No products yet.</div>}
        {products.map((p) => (
          <DropdownMenuItem key={p.id} onClick={() => onSwitchProduct(p.id)} className="justify-between gap-2">
            <span className="truncate">{p.name}</span>
            {p.id === activeProduct && <Check className="h-4 w-4 shrink-0" />}
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href={activeWs ? `/workspaces/${activeWs}/products` : '/products'}><LayoutGrid className="mr-2 h-4 w-4" /> All products</Link>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href="/onboarding?product=1"><Plus className="mr-2 h-4 w-4" /> New product</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  const AccountMenu = ({ children }: { children: React.ReactNode }) => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className="w-60">
        {user && (
          <div className="px-2 py-1.5">
            <div className="truncate text-sm font-medium">{user.username}</div>
            <div className="truncate text-xs text-muted-foreground">{user.email}</div>
          </div>
        )}
        <DropdownMenuSeparator />
        {/* Workspace switching is a nested dropdown (no inline workspace name — the chip already shows it). */}
        <DropdownMenuSub>
          <DropdownMenuSubTrigger>
            <ArrowLeftRight className="mr-2 h-4 w-4" /> Switch workspace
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
          <Link href="/settings"><Settings className="mr-2 h-4 w-4" /> Settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem onClick={handleLogout}>
          <LogOut className="mr-2 h-4 w-4" /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  // ── Narrow (60px) — icons only, same nesting ──────────────────────────────
  if (collapsed) {
    return (
      <nav className="rail flex h-full w-[60px] shrink-0 flex-col items-center gap-1 py-3">
        <button onClick={onToggle} title="Expand navigation"
          className="flex h-[38px] w-[38px] shrink-0 items-center justify-center rounded-[10px] bg-primary text-[16px] font-bold text-primary-foreground">
          R
        </button>

        {/* Workspace surfaces (switch + settings live in the account chip) */}
        <div className="mt-1 flex shrink-0 flex-col items-center gap-1">
          {WORKSPACE_NAV.map(({ key, label, href, Icon, active, muted, badge }) => (
            <Link key={key} href={href} title={label} className={cn(rowCls(active, muted), 'nav-row relative h-10 w-10 justify-center')}>
              <NavIcon nav={key} Fallback={Icon} className="h-[18px] w-[18px]" />
              {key === 'inbox' && !!badge && badge > 0 && (
                <span className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-primary ring-2 ring-card" />
              )}
            </Link>
          ))}
        </div>

        <div className="my-1 h-px w-6 shrink-0 bg-border" />

        {/* Product band — nested (accent bar + tint) */}
        {products.length === 0 ? (
          <>
            <Link href="/onboarding?product=1" title="New product"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-[10px] border border-dashed border-muted-foreground/30 text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground">
              <Plus className="h-[18px] w-[18px]" />
            </Link>
            <div className="flex-1" />
          </>
        ) : (
          <div className="flex min-h-0 flex-1 flex-col items-center gap-1 overflow-y-auto rounded-l-[4px] rounded-r-[12px] border-l-2 border-primary bg-muted/50 px-[7px] py-2">
            <ProductPicker>
              <button title={currentProduct ? `${currentProduct.name} · Product` : 'Choose a product'}
                className={cn('flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-[10px] font-semibold',
                  currentProduct ? 'bg-primary text-primary-foreground ring-[3px] ring-primary/15' : 'border border-dashed border-primary/50 text-primary')}>
                {currentProduct ? initials(currentProduct.name) : <Plus className="h-[15px] w-[15px]" />}
              </button>
            </ProductPicker>
            {currentProduct && PRODUCT_TABS.map(({ key, label, seg, Icon, muted }) => (
              <Link key={key} href={`${productBase}${seg}`} title={label} className={cn(rowCls(tabActive(seg), muted), 'nav-row h-10 w-10 justify-center')}>
                <NavIcon nav={key} Fallback={Icon} className="h-[18px] w-[18px]" />
              </Link>
            ))}
          </div>
        )}

        {/* Repositories — the list, plus the current repo's surfaces as icons */}
        <div className="mt-1 flex shrink-0 flex-col items-center gap-1">
          <Link href="/repositories" title="Repositories"
            className={cn(rowCls(pathname.startsWith('/repositories')), 'nav-row h-10 w-10 justify-center')}>
            <FolderGit2 className="h-[18px] w-[18px]" />
          </Link>
          {currentRepoKey && getRepoNavigation(segs[1], segs[2]).map((item) => (
            <Link key={item.href} href={item.href} title={`${segs[2]} · ${item.title}`}
              className={cn(rowCls(subActive(item.href)), 'nav-row h-9 w-9 justify-center')}>
              <item.icon className="h-[16px] w-[16px]" />
            </Link>
          ))}
        </div>

        {/* Account chip — user + workspace control (switch · settings · sign out) */}
        <AccountMenu>
          <button title={`${userName} · ${activeWsName}`}
            className="mt-1 flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[10.5px] font-semibold text-white">
            {initials(userName)}
          </button>
        </AccountMenu>
      </nav>
    );
  }

  // ── Wide (238px) — labels ─────────────────────────────────────────────────
  return (
    <nav className="rail flex h-full w-[238px] shrink-0 flex-col px-2.5 pb-2.5 pt-3">
      {/* Brand */}
      <div className="flex shrink-0 items-center gap-2.5 px-0.5">
        <span className="flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-[9px] bg-primary text-[15px] font-bold tracking-tight text-primary-foreground">R</span>
        <span className="min-w-0 flex-1 truncate text-[15.5px] font-bold tracking-tight text-foreground">Ramanaos</span>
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

      {/* Scroll region: the PRODUCT band, then REPOSITORIES (Linear-style collapsible repo rows). */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
      {/* PRODUCT band — nested scope: 2px accent bar + tint */}
      {products.length === 0 ? (
        <>
          <Link href="/onboarding?product=1"
            className="flex shrink-0 items-center gap-2.5 rounded-[10px] border border-dashed border-muted-foreground/30 px-2.5 py-2 text-left text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground">
            <Plus className="h-[17px] w-[17px] shrink-0" />
            <span className="flex-1 truncate text-[13px] font-semibold tracking-tight">New product</span>
          </Link>
        </>
      ) : (
        <div className="flex shrink-0 flex-col rounded-l-[4px] rounded-r-[12px] border-l-2 border-primary bg-muted/50">
          <div className="flex flex-col gap-0.5 p-2">
            <ProductPicker>
              <button className={cn('flex w-full items-center gap-2.5 rounded-[10px] px-2 py-[7px] text-left transition-colors',
                currentProduct ? 'border border-border bg-card hover:bg-muted' : 'border border-dashed border-primary/40 bg-primary/[0.04] hover:bg-primary/[0.07]')}>
                {currentProduct ? (
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-[10.5px] font-semibold text-primary-foreground ring-[3px] ring-primary/15">{initials(currentProduct.name)}</span>
                ) : (
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary"><Plus className="h-[15px] w-[15px]" /></span>
                )}
                <span className="min-w-0 flex-1">
                  <span className={cn('block truncate text-[13px] font-semibold tracking-tight', currentProduct ? 'text-foreground' : 'text-primary')}>{currentProduct?.name || 'Choose a product'}</span>
                  <span className="block truncate text-[10.5px] text-muted-foreground">Product</span>
                </span>
                <ChevronsUpDown className="h-[13px] w-[13px] shrink-0 text-muted-foreground" />
              </button>
            </ProductPicker>

            {currentProduct ? (
              <div className="mt-1 flex flex-col gap-0.5">
                {PRODUCT_TABS.map(({ key, label, seg, Icon, muted }) => (
                  <Link key={key} href={`${productBase}${seg}`} className={cn(rowCls(tabActive(seg), muted), 'nav-row h-[34px] gap-3 px-2.5')}>
                    <NavIcon nav={key} Fallback={Icon} className="h-[18px] w-[18px] shrink-0" />
                    <span className="flex-1 truncate text-[13.5px] font-medium tracking-tight">{label}</span>
                  </Link>
                ))}
              </div>
            ) : (
              <p className="mt-2 px-1 text-[11.5px] leading-relaxed text-muted-foreground">Pick a product to see its specs, knowledge and activity.</p>
            )}
          </div>
        </div>
      )}

      {/* REPOSITORIES — header links to the full list; each repo expands to its surfaces */}
      <div className="mt-3 flex flex-col gap-0.5">
        <div className="flex items-center gap-1 px-1">
          <Link href="/repositories"
            className={cn('flex-1 truncate rounded-md px-1.5 py-1 text-[11px] font-semibold uppercase tracking-wide transition-colors hover:text-foreground',
              pathname.startsWith('/repositories') ? 'text-primary' : 'text-muted-foreground')}>
            Repositories
          </Link>
          <Link href="/repositories/new" title="New repository"
            className="flex h-6 w-6 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground">
            <Plus className="h-3.5 w-3.5" />
          </Link>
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

      {/* ACCOUNT chip — sticky; the rail's workspace control (switch · settings · sign out in its menu) */}
      <AccountMenu>
        <button className="mt-2 flex w-full shrink-0 items-center gap-2.5 rounded-[10px] px-2 py-2 text-left transition-colors hover:bg-muted">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-semibold text-white">{initials(userName)}</span>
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
