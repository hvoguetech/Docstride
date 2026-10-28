'use client';

/**
 * Document tabs — the Documents header is a tab bar: a pinned "Documents" tab (the list, with the
 * document count) followed by one tab per open document.
 *
 * Route-based: this shell is rendered by docs/layout.tsx, so its state survives moving between the
 * list (/workspaces/{slug}/docs) and a document (/workspaces/{slug}/docs/{docId}). Each page puts
 * <DocumentTabsBar /> in its own header row (with its own controls on the right — the list's view
 * switch + actions, or the document's Publish / Share) and marks its content area with
 * useDocumentTabPanelProps() (the tab panel). The URL is always the real route, so deep links,
 * Back/Forward and every existing "open document" path (list click, New document, Open in Editor, ⌘K,
 * dashboard, issue/approval links) open a tab with no extra wiring.
 *
 *  • The active tab follows the route: the list → "Documents"; a document → its tab.
 *  • Opening a document adds its tab at the end, or switches to it when it is already open.
 *  • Closing the active tab opens its neighbour (next, else previous); none left → the list.
 *  • A "New tab" (/workspaces/{slug}/docs?newtab=<id>) shows the welcome screen — logo, New document,
 *    Ask the agent. The next document opened from it fills that tab in place instead of adding another
 *    one (a document that is already open just switches to its tab). The bar has no "+" for it (product
 *    call), so New tabs only come from such a link.
 *  • Open tabs are remembered per workspace in localStorage.
 *  • Tabs whose document no longer exists (deleted, or inside a deleted folder) drop out once the
 *    workspace's document list has refreshed; tab titles follow renames the same way.
 *
 * Unsaved edits survive switching tabs: DocumentView autosaves a server-side draft as you type and
 * flushes any pending save when it unmounts, so a tab switch never drops text.
 */

import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { useParams, useRouter, useSearchParams } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { FileText, Library } from 'lucide-react';
import { DocstrideGlyph } from '@/components/brand/docstride-logo';
import { useApiQuery } from '@/lib/api-query';
import { EditorTabs, editorTabDomId, type EditorTab } from '@/components/documents/editor-tabs';

interface TabRef { id: string; title?: string; kind?: 'doc' | 'new' }
interface WsDocLite { id: string; title?: string | null; folder_id?: string | null }
interface WsFolderLite { id: string; name: string }

/** localStorage key for a workspace's open tabs. Value: `{ open: TabRef[] }`. */
export const documentsTabsKey = (slug: string) => `documents-tabs:ws:${slug}`;
export const HOME_TAB_ID = 'documents-home';
/** Query param that marks the list route as an empty "New tab": /workspaces/{slug}/docs?newtab=<key>. */
export const NEW_TAB_PARAM = 'newtab';
const NEW_PREFIX = 'new:';
const isNewId = (id: string) => id.startsWith(NEW_PREFIX);
const PANEL_ID = 'documents-tab-panel';

export type DocumentTabKind = 'home' | 'doc' | 'new';

// Saved tabs: documents, plus "New tab" placeholders (id `new:<key>`). Anything else is dropped.
const toTabRef = (t: unknown): TabRef[] => {
  if (!t || typeof (t as TabRef).id !== 'string') return [];
  const { id, title, kind } = t as TabRef;
  if (kind === 'new') return isNewId(id) ? [{ id, kind: 'new' }] : [];
  return (kind ?? 'doc') === 'doc' && !isNewId(id) ? [{ id, title }] : [];
};

export function DocumentTabsShell({ children }: { children: ReactNode }) {
  const { slug, docId } = useParams<{ slug: string; docId?: string }>();
  const routeDocId = docId ?? null;
  const searchParams = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();

  const [tabs, setTabs] = useState<TabRef[]>([]);
  // Which workspace `tabs` belong to. Nothing is saved until this workspace's tabs are restored, so
  // switching workspace can never overwrite one workspace's saved tabs with another's.
  const [tabsFor, setTabsFor] = useState<string | null>(null);

  const listHref = `/workspaces/${slug}/docs`;
  const docHref = (id: string) => `/workspaces/${slug}/docs/${id}`;
  const newKey = routeDocId ? null : searchParams?.get(NEW_TAB_PARAM) || null;
  // The tab the URL points at (null = the list, i.e. the home tab).
  const routeTabId = routeDocId ?? (newKey ? NEW_PREFIX + newKey : null);
  const activeId = routeTabId ?? HOME_TAB_ID;
  const tabHref = (id: string) => (id === HOME_TAB_ID ? listHref
    : isNewId(id) ? `${listHref}?${NEW_TAB_PARAM}=${encodeURIComponent(id.slice(NEW_PREFIX.length))}`
    : docHref(id));
  const routeTabRef = (id: string): TabRef => (isNewId(id)
    ? { id, kind: 'new' }
    : { id, title: docById.get(id)?.title || undefined });

  // Same query (key + URL) the Folders tree uses, so both share one cache and every invalidation the
  // tree / list / editor already does (create, rename, move, delete) refreshes the tabs too. It also
  // gives the home tab its document count.
  const { data: docsResp, isSuccess, isFetching } = useApiQuery<{ documents: WsDocLite[] }>(
    ['ws-docs', slug], `/workspaces/${slug}/documents`,
  );
  const docById = useMemo(
    () => new Map((docsResp?.documents ?? []).map((d) => [d.id, d] as const)),
    [docsResp],
  );
  // Folder names for the tab tooltips ("Folder › Title") — the same cached query the tree uses.
  const { data: folders } = useApiQuery<WsFolderLite[]>(['ws-folders', slug], `/workspaces/${slug}/folders`);
  const folderName = useMemo(() => new Map((folders ?? []).map((f) => [f.id, f.name] as const)), [folders]);

  // Restore this workspace's tabs (and add the tab in the URL).
  useEffect(() => {
    let saved: { open?: unknown } = {};
    try { saved = JSON.parse(localStorage.getItem(documentsTabsKey(slug)) || '{}') ?? {}; } catch { /* ignore */ }
    let open: TabRef[] = Array.isArray(saved.open) ? saved.open.flatMap(toTabRef) : [];
    if (routeTabId && !open.some((t) => t.id === routeTabId)) open = [...open, isNewId(routeTabId) ? { id: routeTabId, kind: 'new' } : { id: routeTabId }];
    setTabs(open);
    setTabsFor(slug);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug]);

  // Follow the route: a document (or New tab) URL opens its tab unless it is already open — at the
  // end, or, when a document is opened from an empty New tab, in that tab's place.
  const prevRouteTab = useRef<string | null>(null);
  useEffect(() => {
    if (tabsFor !== slug) return;
    const from = prevRouteTab.current;
    prevRouteTab.current = routeTabId;
    if (!routeTabId) return;
    setTabs((prev) => {
      if (prev.some((t) => t.id === routeTabId)) return prev;
      const ref = routeTabRef(routeTabId);
      const at = ref.kind !== 'new' && from && isNewId(from) ? prev.findIndex((t) => t.id === from) : -1;
      if (at < 0) return [...prev, ref];
      const next = prev.slice();
      next[at] = ref;
      return next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [routeTabId, tabsFor, slug]);

  // Persist.
  useEffect(() => {
    if (tabsFor !== slug) return;
    try { localStorage.setItem(documentsTabsKey(slug), JSON.stringify({ open: tabs })); } catch { /* ignore */ }
  }, [tabs, tabsFor, slug]);

  // A document that isn't in the (possibly cached) list yet — e.g. just created elsewhere — refreshes
  // the list once, so the prune below never drops its tab on stale data.
  const refreshedFor = useRef<string | null>(null);
  useEffect(() => {
    if (!routeDocId || !isSuccess || isFetching || docById.has(routeDocId) || refreshedFor.current === routeDocId) return;
    refreshedFor.current = routeDocId;
    void qc.invalidateQueries({ queryKey: ['ws-docs', slug] });
  }, [routeDocId, isSuccess, isFetching, docById, qc, slug]);

  // Once the list is fresh: drop tabs whose document is gone and pick up renamed titles. The document
  // in the URL is never dropped (it may be one the list leaves out, e.g. an archived doc opened by link).
  useEffect(() => {
    if (tabsFor !== slug || !isSuccess || isFetching) return;
    setTabs((prev) => {
      let changed = false;
      const next = prev.flatMap((t): TabRef[] => {
        if (t.kind === 'new') return [t];
        const d = docById.get(t.id);
        if (!d) {
          if (t.id === routeDocId) return [t];
          changed = true;
          return [];
        }
        const title = d.title || 'Untitled';
        if (title === t.title) return [t];
        changed = true;
        return [{ ...t, title }];
      });
      return changed ? next : prev;
    });
  }, [docById, isSuccess, isFetching, tabsFor, slug, routeDocId]);

  const selectTab = (id: string) => {
    if (id !== activeId) router.push(tabHref(id));
  };

  const closeTab = (id: string) => {
    const i = tabs.findIndex((t) => t.id === id);
    if (i < 0) return;
    const next = tabs.filter((t) => t.id !== id);
    setTabs(next);
    if (id !== activeId) return;
    const neighbour = next[Math.min(i, next.length - 1)];
    // replace, not push: Back shouldn't lead into a tab that was just closed.
    router.replace(neighbour ? tabHref(neighbour.id) : listHref);
  };

  const count = isSuccess ? docsResp?.documents?.length ?? 0 : null;
  const items: EditorTab[] = [
    {
      id: HOME_TAB_ID,
      title: 'Documents',
      pinned: true,
      hint: 'All documents',
      icon: <Library aria-hidden className="h-[18px] w-[18px] shrink-0" />,
      badge: count != null ? (
        <span className="inline-flex h-[21px] min-w-[23px] items-center justify-center rounded-full bg-primary/10 px-1.5 text-[11.5px] font-semibold tabular-nums text-primary dark:text-foreground">
          <span aria-hidden>{count}</span>
          <span className="sr-only">, {count} document{count === 1 ? '' : 's'}</span>
        </span>
      ) : null,
    },
    ...tabs.map((t) => {
      if (t.kind === 'new') {
        return { id: t.id, title: 'New tab', hint: 'New tab', icon: <DocstrideGlyph size={14} /> };
      }
      const d = docById.get(t.id);
      const title = d?.title || t.title || 'Untitled';
      return {
        id: t.id,
        title,
        hint: d?.folder_id && folderName.get(d.folder_id) ? `${folderName.get(d.folder_id)} › ${title}` : title,
        icon: <FileText aria-hidden className="h-3.5 w-3.5 shrink-0" />,
      };
    }),
  ];

  const ctx: DocumentTabsContextValue = {
    bar: tabsFor === slug ? (
      <EditorTabs tabs={items} activeId={activeId} onSelect={selectTab} onClose={closeTab} panelId={PANEL_ID} />
    ) : null,
    panelProps: { id: PANEL_ID, role: 'tabpanel', 'aria-labelledby': editorTabDomId(activeId) },
    activeKind: !routeTabId ? 'home' : isNewId(routeTabId) ? 'new' : 'doc',
  };

  return <DocumentTabsContext.Provider value={ctx}>{children}</DocumentTabsContext.Provider>;
}

// ── For the pages ─────────────────────────────────────────────────────────────────────────────────

interface TabPanelProps { id: string; role?: 'tabpanel'; 'aria-labelledby'?: string }
interface DocumentTabsContextValue { bar: ReactNode; panelProps: TabPanelProps; activeKind: DocumentTabKind }
const DocumentTabsContext = createContext<DocumentTabsContextValue | null>(null);

/** The tab bar, for the left of a page's header row. Renders nothing outside the Documents section
 *  (or until this workspace's tabs are restored) — check `useHasDocumentTabs()` for a fallback. */
export function DocumentTabsBar() {
  return <>{useContext(DocumentTabsContext)?.bar ?? null}</>;
}

/** Whether the page is inside the Documents tabs shell (so it should show the bar, not its own title). */
export function useHasDocumentTabs(): boolean {
  return useContext(DocumentTabsContext) != null;
}

/** Spread onto the content area under the header: it becomes the tab panel the active tab controls. */
export function useDocumentTabPanelProps(): Partial<TabPanelProps> {
  return useContext(DocumentTabsContext)?.panelProps ?? {};
}

/** What the active tab is: the list ('home'), a document ('doc') or an empty New tab ('new'). Null
 *  outside the Documents tabs shell. */
export function useActiveDocumentTabKind(): DocumentTabKind | null {
  return useContext(DocumentTabsContext)?.activeKind ?? null;
}
