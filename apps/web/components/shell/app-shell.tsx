'use client';

/**
 * AppShell — the redesign's top-level chrome: the full-height dark rail, an optional 272px
 * contextual side panel, and the page content, on the tinted canvas. Replaces the old sticky
 * top bar + horizontal-ish AppNav. Owns the shared state (active workspace, rail collapse,
 * ⌘K palette, active section) and passes it to the presentational pieces.
 *
 * Rendered from app/(app)/layout.tsx (a server component that resolves auth) with the page
 * tree as children.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { usePathname, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { Search, Sparkles } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { AppRail, type RailSection } from './app-rail';
import { ContextPanel } from './context-panel';
import { CommandPalette } from './command-palette';
import { AskPanel } from './ask-panel';
import { NotificationsPopover } from './notifications-popover';

const COLLAPSED_KEY = 'app-nav-collapsed';
const ACTIVE_WS_KEY = 'settings.workspaceSlug';
const PRODUCT_KEY = (ws: string) => `settings.productId:${ws}`;

// Known top-level (app) sections. Anything else with a two-segment path is a per-repo route
// (/[owner]/[repo]/*), which owns its own chrome — used to suppress the shell top bar there.
const APP_SECTIONS = new Set([
  'workspaces', 'documents', 'inbox', 'reviews', 'builder', 'dashboard', 'admin', 'fleet',
  'products', 'projects', 'repositories', 'settings', 'migrate', 'invite',
]);

interface Ws { slug: string; name?: string; owner_id?: string }
interface ProductLite { id: string; name: string; slug?: string }

/** Whether — and for which section — the 272px context panel shows (list surfaces only).
 * Ask (/builder) is intentionally excluded: the Builder renders its own chat-history rail
 * (BuilderLibrary), which serves as the design's Ask side panel — showing the shell panel
 * too would double the chat rail. The Products listing panel is gone (the listing page was
 * removed; products live in the rail switcher now). The rail derives its own active state from
 * the pathname, so no railSection() is needed here anymore. */
function panelSection(pathname: string): RailSection {
  if (pathname.startsWith('/inbox') || pathname.startsWith('/reviews')) return 'inbox';
  return null;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useCurrentUser();

  const [collapsed, setCollapsed] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [askOpen, setAskOpen] = useState(false);

  useEffect(() => {
    try { setCollapsed(window.localStorage.getItem(COLLAPSED_KEY) === '1'); } catch { /* ignore */ }
  }, []);
  const toggleCollapsed = () =>
    setCollapsed((prev) => {
      const next = !prev;
      try { window.localStorage.setItem(COLLAPSED_KEY, next ? '1' : '0'); } catch { /* ignore */ }
      return next;
    });

  // Global ⌘K / Ctrl-K → command palette.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // Live unread @mention count for the Inbox badge (polls; fails silently) — parity with old AppNav.
  const { data: mentionUnread } = useQuery<{ count: number }>({
    queryKey: ['mentions-unread'],
    queryFn: () => apiFetch('/me/mentions/unread-count'),
    retry: false,
    refetchInterval: 60000,
  });
  const unread = mentionUnread?.count ?? 0;

  // Active workspace — same resolution the old rail used (remembered → owned → first).
  const { data: wsData, isFetching: wsFetching } = useQuery<{ workspaces: Ws[] }>({
    queryKey: ['workspaces-shell'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });
  const workspaces = useMemo(() => wsData?.workspaces ?? [], [wsData]);
  const [activeWs, setActiveWs] = useState('');
  useEffect(() => {
    if (!workspaces.length || activeWs) return;
    let saved = '';
    try { saved = window.localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setActiveWs(pick.slug);
  }, [workspaces, user?.id, activeWs]);

  // Inside /workspaces/{slug}, keep context in sync with the URL.
  const pathWs = pathname.match(/^\/workspaces\/([^/]+)/)?.[1] ?? '';
  useEffect(() => {
    if (pathWs) {
      setActiveWs(pathWs);
      try { window.localStorage.setItem(ACTIVE_WS_KEY, pathWs); } catch { /* ignore */ }
    }
  }, [pathWs]);
  const effectiveWs = pathWs || activeWs;

  // Products for the active workspace — powers the rail's product switcher AND the first-run gate.
  const { data: productsData } = useQuery<ProductLite[]>({
    queryKey: ['products-shell', effectiveWs],
    queryFn: () => apiFetch(`/workspaces/${effectiveWs}/products`),
    enabled: !!effectiveWs,
    retry: false,
  });
  const products = useMemo(() => productsData ?? [], [productsData]);

  // First-run gate (atlas): send a signed-in user to /onboarding ONLY when they have no workspace.
  // Products are OPTIONAL now (a workspace can be documentation-only), so a zero-product workspace is
  // a valid steady state and no longer forces onboarding. Fails OPEN — undefined while loading/on error.
  // Wait for the query to SETTLE (`!wsFetching`): a stale-cached empty list — e.g. right after a
  // brand-new account creates its first workspace in onboarding — is still being refetched, and
  // bouncing on it would send the user straight back to /onboarding after they just finished it.
  useEffect(() => {
    if (wsData && !wsFetching && workspaces.length === 0) router.replace('/onboarding');
  }, [wsData, wsFetching, workspaces.length, router]);

  // Active product — URL wins inside a product route; otherwise the remembered one, else the first.
  // Keyed by product UUID (slug is display-only), remembered per workspace.
  const pathProductId = pathname.match(/^\/workspaces\/[^/]+\/products\/([^/]+)/)?.[1];
  const pathProduct = pathProductId && pathProductId !== 'new' ? pathProductId : '';
  const [activeProduct, setActiveProduct] = useState('');
  useEffect(() => {
    if (!effectiveWs) return;
    if (pathProduct) {
      setActiveProduct(pathProduct);
      try { window.localStorage.setItem(PRODUCT_KEY(effectiveWs), pathProduct); } catch { /* ignore */ }
      return;
    }
    if (!products.length) { setActiveProduct(''); return; }
    setActiveProduct((prev) => {
      if (prev && products.some((p) => p.id === prev)) return prev;
      let saved = '';
      try { saved = window.localStorage.getItem(PRODUCT_KEY(effectiveWs)) || ''; } catch { /* ignore */ }
      return (products.find((p) => p.id === saved) || products[0])?.id || '';
    });
  }, [effectiveWs, pathProduct, products]);

  const switchWs = useCallback((slug: string) => {
    setActiveWs(slug);
    try { window.localStorage.setItem(ACTIVE_WS_KEY, slug); } catch { /* ignore */ }
    router.push('/documents');
  }, [router]);

  const switchProduct = useCallback((id: string) => {
    setActiveProduct(id);
    try { window.localStorage.setItem(PRODUCT_KEY(effectiveWs), id); } catch { /* ignore */ }
    router.push(`/workspaces/${effectiveWs}/products/${id}`);
  }, [effectiveWs, router]);

  const panel = panelSection(pathname);
  const openSearch = useCallback(() => setPaletteOpen(true), []);
  const activeWsName = workspaces.find((w) => w.slug === effectiveWs)?.name || effectiveWs || 'Workspace';

  // The top bar rides above the pivot surfaces. It's suppressed on two full-height, self-chromed
  // worlds so they stay pixel-identical: (1) the legacy per-repo pages (/[owner]/[repo]/*) with
  // their own nav + nested h-screen Assistant shell; (2) the canonical document editor
  // (/workspaces/{slug}/docs/{docId}) — it carries its own header + AI-chat rail, and the user
  // asked to leave the editor untouched, so the global Ask/Bell don't stack a second bar on it.
  const seg0 = pathname.split('/').filter(Boolean)[0] ?? '';
  const isRepoRoute = /^\/[^/]+\/[^/]+/.test(pathname) && !APP_SECTIONS.has(seg0);
  const isDocEditor = /^\/workspaces\/[^/]+\/docs\/[^/]+/.test(pathname);
  const showTopBar = !isRepoRoute && !isDocEditor;

  // Where the top bar (and thus the Ask trigger) is hidden, don't leave the panel orphaned —
  // close it so it never lingers over the doc editor / repo pages with no way to toggle it.
  useEffect(() => { if (!showTopBar) setAskOpen(false); }, [showTopBar]);

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <AppRail
        collapsed={collapsed}
        onToggle={toggleCollapsed}
        user={user}
        workspaces={workspaces}
        activeWs={effectiveWs}
        onSwitchWs={switchWs}
        products={products}
        activeProduct={activeProduct}
        onSwitchProduct={switchProduct}
        unread={unread}
      />
      {panel && <ContextPanel section={panel} slug={effectiveWs} onOpenSearch={openSearch} />}
      <div className="flex min-w-0 flex-1 flex-col">
        {showTopBar && (
          <TopBar
            unread={unread}
            askOpen={askOpen}
            onOpenAsk={() => setAskOpen(true)}
            onOpenSearch={openSearch}
          />
        )}
        <main className="min-h-0 flex-1 overflow-y-auto">{children}</main>
      </div>
      <AskPanel
        open={askOpen}
        onClose={() => setAskOpen(false)}
        slug={effectiveWs}
        workspaceName={activeWsName}
      />
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}

/**
 * TopBar — the shell's slim global utility strip above the page content (pivot). Left: Search (moved
 * from the rail; opens the ⌘K command palette). Right: the notification Bell (a preview popover over
 * the live @mention feed — the full page opens from the Inbox nav) and an Ask button that opens the
 * workspace-wide AskPanel.
 */
function TopBar({
  unread,
  askOpen,
  onOpenAsk,
  onOpenSearch,
}: {
  unread: number;
  askOpen: boolean;
  onOpenAsk: () => void;
  onOpenSearch: () => void;
}) {
  return (
    <div className="flex h-11 shrink-0 items-center gap-2 border-b border-border bg-background px-3">
      <button
        onClick={onOpenSearch}
        title="Search — ⌘K"
        className="flex h-8 w-full max-w-[300px] items-center gap-2 rounded-lg border border-border bg-muted/40 px-2.5 text-[13px] text-muted-foreground transition-colors hover:bg-muted"
      >
        <Search className="h-4 w-4 shrink-0" />
        <span className="flex-1 text-left">Search</span>
        <span className="font-mono text-[11px]">⌘K</span>
      </button>
      <div className="ml-auto flex items-center gap-1">
        <NotificationsPopover unread={unread} />
        <button
          onClick={onOpenAsk}
          title="Ask — workspace assistant"
          className={cn(
            'flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-[13px] font-medium text-muted-foreground transition-colors hover:bg-muted hover:text-foreground',
            askOpen && 'bg-muted text-foreground',
          )}
        >
          <Sparkles className="h-[17px] w-[17px] text-primary" />
          <span>Ask</span>
        </button>
      </div>
    </div>
  );
}
