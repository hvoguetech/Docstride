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
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { AppRail, type RailSection } from './app-rail';
import { ContextPanel } from './context-panel';
import { CommandPalette } from './command-palette';

const COLLAPSED_KEY = 'app-nav-collapsed';
const ACTIVE_WS_KEY = 'settings.workspaceSlug';

interface Ws { slug: string; name?: string; owner_id?: string }

/** Which primary surface the current route belongs to (drives the rail highlight). */
function railSection(pathname: string): RailSection {
  if (pathname.startsWith('/builder') || pathname.startsWith('/ask')) return 'ask';
  if (pathname.startsWith('/documents') || /^\/workspaces\/[^/]+\/docs/.test(pathname)) return 'documents';
  if (pathname.startsWith('/products') || pathname.startsWith('/repositories')
    || /^\/workspaces\/[^/]+\/products/.test(pathname)) return 'products';
  if (pathname.startsWith('/inbox') || pathname.startsWith('/reviews') || pathname.startsWith('/fleet')) return 'inbox';
  if (pathname.startsWith('/settings') || pathname.startsWith('/admin')
    || /^\/workspaces\/[^/]+\/(settings|team|roles|agents|skills|connections|ai-settings|governance|approvals|document|glossary|tech-stack|spec-pipelines|pipelines|support|access)/.test(pathname)) return 'settings';
  return null;   // repo-scoped /[owner]/[repo]/… and workspace overview keep the rail neutral
}

/** Whether — and for which section — the 272px context panel shows (list surfaces only).
 * Ask (/builder) is intentionally excluded: the Builder renders its own chat-history rail
 * (BuilderLibrary), which serves as the design's Ask side panel — showing the shell panel
 * too would double the chat rail. */
function panelSection(pathname: string): RailSection {
  if (pathname === '/products' || /^\/workspaces\/[^/]+\/products\/?$/.test(pathname)) return 'products';
  // Documents intentionally excluded: the Documents page now carries its own filter bar
  // (search · product · reviewer · sort), which supersedes the context panel's library/scope list.
  if (pathname.startsWith('/inbox') || pathname.startsWith('/reviews')) return 'inbox';
  return null;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useCurrentUser();

  const [collapsed, setCollapsed] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);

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
  const { data: wsData } = useQuery<{ workspaces: Ws[] }>({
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

  const switchWs = useCallback((slug: string) => {
    setActiveWs(slug);
    try { window.localStorage.setItem(ACTIVE_WS_KEY, slug); } catch { /* ignore */ }
    router.push(`/workspaces/${slug}`);
  }, [router]);

  const active = railSection(pathname);
  const panel = panelSection(pathname);
  const openSearch = useCallback(() => setPaletteOpen(true), []);

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <AppRail
        collapsed={collapsed}
        onToggle={toggleCollapsed}
        active={active}
        user={user}
        unread={unread}
        workspaces={workspaces}
        activeWs={effectiveWs}
        onSwitchWs={switchWs}
        onOpenSearch={openSearch}
      />
      {panel && <ContextPanel section={panel} slug={effectiveWs} onOpenSearch={openSearch} />}
      <main className="min-w-0 flex-1 overflow-y-auto">{children}</main>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} />
    </div>
  );
}
