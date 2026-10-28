// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement, Fragment } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

// ── A tiny in-memory router: push/replace change the "URL" and re-render the shell. ──
let path = '/workspaces/acme/docs';
const pushes: string[] = [];
const replaces: string[] = [];
let rerender: () => void = () => {};
const paramsFor = (p: string) => {
  const m = p.match(/^\/workspaces\/([^/]+)\/docs(?:\/([^/?#]+))?/);
  return { slug: m?.[1] ?? '', ...(m?.[2] ? { docId: m[2] } : {}) };
};
vi.mock('next/navigation', () => ({
  useParams: () => paramsFor(path),
  usePathname: () => path.split('?')[0],
  useSearchParams: () => new URLSearchParams(path.split('?')[1] ?? ''),
  useRouter: () => ({
    push: (h: string) => { pushes.push(h); path = h; rerender(); },
    replace: (h: string) => { replaces.push(h); path = h; rerender(); },
  }),
}));
const invalidations: unknown[] = [];
vi.mock('@tanstack/react-query', () => ({
  useQueryClient: () => ({ invalidateQueries: (q: unknown) => { invalidations.push(q); return Promise.resolve(); } }),
}));
// The workspace's documents and folders (GET /workspaces/{slug}/documents · /folders).
let docs: { id: string; title: string; folder_id?: string | null }[] = [];
let folders: { id: string; name: string }[] = [];
vi.mock('@/lib/api-query', () => ({
  useApiQuery: (key: unknown[]) => (key[0] === 'ws-folders'
    ? { data: folders, isSuccess: true, isFetching: false }
    : { data: { documents: docs }, isSuccess: true, isFetching: false }),
}));

import {
  DocumentTabsShell, DocumentTabsBar, documentsTabsKey, useDocumentTabPanelProps, useHasDocumentTabs, HOME_TAB_ID,
  useActiveDocumentTabKind,
} from './document-tabs';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
Element.prototype.scrollIntoView = function () {};

// A page the way the real ones are built: header row = tab bar + the page's own controls, then the
// content as the tab panel.
function Page() {
  const panel = useDocumentTabPanelProps();
  const has = useHasDocumentTabs();
  const kind = useActiveDocumentTabKind();
  return createElement(Fragment, null,
    createElement('header', { id: 'hdr' }, createElement(DocumentTabsBar), createElement('button', { id: 'page-control' }, has ? 'controls' : 'no-shell')),
    createElement('div', { ...panel, 'data-testid': 'content', 'data-kind': kind }, path));
}

let root: Root; let host: HTMLDivElement;
const draw = () => root.render(createElement(DocumentTabsShell, null, createElement(Page)));
beforeEach(() => {
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
  localStorage.clear(); pushes.length = 0; replaces.length = 0; invalidations.length = 0;
  docs = [{ id: 'a', title: 'Alpha', folder_id: 'f1' }, { id: 'b', title: 'Beta' }, { id: 'c', title: 'Gamma' }];
  folders = [{ id: 'f1', name: 'Specs' }];
  path = '/workspaces/acme/docs';
  rerender = () => draw();
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

const go = (p: string) => act(() => { path = p; draw(); });
const tabs = () => Array.from(host.querySelectorAll<HTMLButtonElement>('[role="tab"]'));
const titles = () => tabs().map((t) => t.querySelector('.truncate')?.textContent);
const active = () => tabs().find((t) => t.getAttribute('aria-selected') === 'true')?.querySelector('.truncate')?.textContent ?? null;
const click = (el: Element | undefined | null) => act(() => { (el as HTMLElement).click(); });
const closeBtn = (title: string) => host.querySelector(`button[title="Close ${title} (Delete)"]`);
const plus = () => host.querySelector<HTMLButtonElement>('button[aria-label="New tab"]');
const kind = () => host.querySelector('[data-testid="content"]')!.getAttribute('data-kind');
const saved = () => JSON.parse(localStorage.getItem(documentsTabsKey('acme'))!).open as { id: string; kind?: string }[];
const key = (el: Element, k: string) => act(() => { el.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true })); });

describe('Documents tab bar', () => {
  it('always starts with a pinned "Documents" tab carrying the count; selected on the list', () => {
    go('/workspaces/acme/docs');
    expect(titles()).toEqual(['Documents']);
    expect(active()).toBe('Documents');
    expect(tabs()[0].textContent).toContain('3');
    expect(tabs()[0].textContent).toContain('3 documents');           // screen-reader text
    expect(tabs()[0].id).toBe(`editor-tab-${HOME_TAB_ID}`);
    expect(host.querySelector('[data-testid="content"]')!.getAttribute('aria-labelledby')).toBe(tabs()[0].id);
  });

  it('sits in the page header next to the page’s own controls', () => {
    go('/workspaces/acme/docs/a');
    const hdr = host.querySelector('#hdr')!;
    expect(hdr.querySelector('[role="tablist"]')).not.toBeNull();
    expect(hdr.querySelector('#page-control')!.textContent).toBe('controls');
  });

  it('opens every document in its own tab after "Documents"; reopening just switches to it', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    expect(titles()).toEqual(['Documents', 'Alpha', 'Beta']);
    expect(active()).toBe('Beta');
    go('/workspaces/acme/docs/a');
    expect(titles()).toEqual(['Documents', 'Alpha', 'Beta']);
    expect(active()).toBe('Alpha');
    go('/workspaces/acme/docs');
    expect(active()).toBe('Documents');
    expect(titles()).toEqual(['Documents', 'Alpha', 'Beta']);   // the list keeps the open tabs
  });

  it('clicking a tab navigates: Documents → the list, a document → that document', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    click(tabs()[0]);
    expect(pushes.at(-1)).toBe('/workspaces/acme/docs');
    click(tabs()[1]);
    expect(pushes.at(-1)).toBe('/workspaces/acme/docs/a');
    expect(active()).toBe('Alpha');
  });

  it('closing the active tab opens its neighbour (next, else previous), then the list', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    go('/workspaces/acme/docs/c');
    go('/workspaces/acme/docs/b');
    click(closeBtn('Beta'));
    expect(titles()).toEqual(['Documents', 'Alpha', 'Gamma']);
    expect(replaces.at(-1)).toBe('/workspaces/acme/docs/c');
    click(closeBtn('Gamma'));
    expect(replaces.at(-1)).toBe('/workspaces/acme/docs/a');
    click(closeBtn('Alpha'));
    expect(replaces.at(-1)).toBe('/workspaces/acme/docs');
    expect(titles()).toEqual(['Documents']);
    expect(active()).toBe('Documents');
  });

  it('closing an inactive tab does not navigate', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    click(closeBtn('Alpha'));
    expect(titles()).toEqual(['Documents', 'Beta']);
    expect(replaces).toHaveLength(0);
  });

  it('the Documents tab cannot be closed (no ×, Delete ignored)', () => {
    go('/workspaces/acme/docs/a');
    expect(closeBtn('Documents')).toBeNull();
    tabs()[0].focus();
    key(tabs()[0], 'Delete');
    expect(titles()).toEqual(['Documents', 'Alpha']);
    expect(tabs()[0].getAttribute('aria-keyshortcuts')).toBeNull();
    expect(tabs()[1].getAttribute('aria-keyshortcuts')).toBe('Delete');
  });

  it('remembers open tabs per workspace; a deep link is added at the end', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    expect(JSON.parse(localStorage.getItem(documentsTabsKey('acme'))!).open.map((t: { id: string }) => t.id)).toEqual(['a', 'b']);
    act(() => root.unmount()); root = createRoot(host);
    go('/workspaces/acme/docs/c');
    expect(titles()).toEqual(['Documents', 'Alpha', 'Beta', 'Gamma']);
    expect(active()).toBe('Gamma');
  });

  it('restores saved New tabs and drops malformed entries', () => {
    localStorage.setItem(documentsTabsKey('acme'), JSON.stringify({ open: [{ id: 'a', kind: 'doc' }, { id: 'new:x', kind: 'new' }, { id: 'bogus', kind: 'new' }, { nope: 1 }] }));
    go('/workspaces/acme/docs');
    expect(titles()).toEqual(['Documents', 'Alpha', 'New tab']);
    expect(active()).toBe('Documents');
  });

  it('keeps one workspace’s tabs out of another’s', () => {
    go('/workspaces/acme/docs/a');
    act(() => root.unmount()); root = createRoot(host);
    go('/workspaces/other/docs');
    expect(titles()).toEqual(['Documents']);
    expect(JSON.parse(localStorage.getItem(documentsTabsKey('acme'))!).open).toHaveLength(1);
    expect(JSON.parse(localStorage.getItem(documentsTabsKey('other'))!).open).toHaveLength(0);
  });

  it('drops tabs whose document was deleted, picks up renames, and keeps the open document', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    docs = [{ id: 'b', title: 'Beta v2' }];
    go('/workspaces/acme/docs/b');
    expect(titles()).toEqual(['Documents', 'Beta v2']);
    docs = [];
    go('/workspaces/acme/docs/b');
    expect(titles()).toEqual(['Documents', 'Beta v2']);
  });

  it('refreshes the list once when the open document is not in it yet', () => {
    docs = [{ id: 'a', title: 'Alpha' }];
    go('/workspaces/acme/docs/new1');
    expect(invalidations).toEqual([{ queryKey: ['ws-docs', 'acme'] }]);
    expect(titles()).toEqual(['Documents', 'Untitled']);
  });

  it('shows the folder in a document tab’s tooltip', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    expect(tabs()[1].title).toBe('Specs › Alpha');
    expect(tabs()[2].title).toBe('Beta');
    expect(tabs()[0].title).toBe('All documents');
  });

  it('keyboard: arrows move focus only (manual activation); Delete closes a focused document tab', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    expect(tabs().map((t) => t.tabIndex)).toEqual([-1, -1, 0]);   // the active tab is the Tab stop
    tabs()[2].focus();
    key(tabs()[2], 'ArrowRight');                                   // wraps to "Documents"
    expect(document.activeElement).toBe(tabs()[0]);
    expect(active()).toBe('Beta');
    key(tabs()[0], 'End');
    expect(document.activeElement).toBe(tabs()[2]);
    key(tabs()[2], 'Home');
    key(tabs()[0], 'ArrowRight');
    key(tabs()[1], 'Delete');                                       // close Alpha (inactive)
    expect(titles()).toEqual(['Documents', 'Beta']);
    expect(path).toBe('/workspaces/acme/docs/b');
  });

  it('close buttons are hidden from assistive tech and out of the Tab order', () => {
    go('/workspaces/acme/docs/a');
    const x = closeBtn('Alpha')!;
    expect(x.getAttribute('aria-hidden')).toBe('true');
    expect((x as HTMLButtonElement).tabIndex).toBe(-1);
  });

  describe('New tab (?newtab=)', () => {
    const newTab = (k = 'k1') => go(`/workspaces/acme/docs?newtab=${k}`);

    it('the bar has no "+" button', () => {
      go('/workspaces/acme/docs/a');
      expect(plus()).toBeNull();
    });

    it('a New tab link opens an empty New tab at the end and marks the page as a New tab', () => {
      go('/workspaces/acme/docs/a');
      expect(kind()).toBe('doc');
      newTab();
      expect(titles()).toEqual(['Documents', 'Alpha', 'New tab']);
      expect(active()).toBe('New tab');
      expect(kind()).toBe('new');
      expect(host.querySelector('[data-testid="content"]')!.getAttribute('aria-labelledby')).toBe(tabs()[2].id);
      go('/workspaces/acme/docs');
      expect(kind()).toBe('home');
    });

    it('a document opened from a New tab fills that tab instead of adding one', () => {
      go('/workspaces/acme/docs/a');
      go('/workspaces/acme/docs/c');
      newTab();
      go('/workspaces/acme/docs/b');
      expect(titles()).toEqual(['Documents', 'Alpha', 'Gamma', 'Beta']);
      expect(active()).toBe('Beta');
      expect(saved().some((t) => t.kind === 'new')).toBe(false);
    });

    it('opening a document that is already open just switches to it and keeps the New tab', () => {
      go('/workspaces/acme/docs/a');
      newTab();
      go('/workspaces/acme/docs/a');
      expect(titles()).toEqual(['Documents', 'Alpha', 'New tab']);
      expect(active()).toBe('Alpha');
    });

    it('switching away keeps the New tab; documents opened later go at the end; clicking it returns', () => {
      go('/workspaces/acme/docs/a');
      newTab();
      click(tabs()[0]);
      expect(pushes.at(-1)).toBe('/workspaces/acme/docs');
      go('/workspaces/acme/docs/b');
      expect(titles()).toEqual(['Documents', 'Alpha', 'New tab', 'Beta']);
      click(tabs()[2]);
      expect(pushes.at(-1)).toBe('/workspaces/acme/docs?newtab=k1');
      expect(active()).toBe('New tab');
    });

    it('is remembered, never pruned, and closes like any tab', () => {
      go('/workspaces/acme/docs/a');
      newTab();
      expect(saved()).toEqual([{ id: 'a', title: 'Alpha' }, { id: 'new:k1', kind: 'new' }]);
      docs = [];
      go(path);
      expect(titles()).toEqual(['Documents', 'New tab']);   // Alpha was deleted; the New tab stays
      click(closeBtn('New tab'));
      expect(replaces.at(-1)).toBe('/workspaces/acme/docs');
      expect(titles()).toEqual(['Documents']);
    });
  });

  it('dividers sit between inactive tabs only, never next to the open tab', () => {
    go('/workspaces/acme/docs/a');
    go('/workspaces/acme/docs/b');
    go('/workspaces/acme/docs/c');
    go('/workspaces/acme/docs/a');
    // [Documents][Alpha*][Beta][Gamma] → only Gamma (left of it: Beta) gets a divider.
    const wrappers = tabs().map((t) => t.closest('.group')!);
    expect(wrappers.map((w) => w.className.includes('before:bg-foreground/15'))).toEqual([false, false, false, true]);
    expect(wrappers[1].className).toContain('tab-chrome-active');
  });
});
