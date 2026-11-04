// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import { WhatsChangedBanner, type ChangeEvent } from './whats-changed-banner';

vi.mock('@/lib/use-current-user', () => ({ useCurrentUser: () => ({ user: { username: 'alice' } }) }));
// The server's "last visited" — each test sets what POST …/view returns (null = first visit),
// or makes it fail to exercise the localStorage fallback.
let serverPrev: string | null = null;
let serverDown = false;
const viewCalls: string[] = [];
vi.mock('@/lib/use-api', () => ({
  apiFetch: async (path: string) => {
    viewCalls.push(path);
    if (serverDown) throw new Error('offline');
    return { previous_viewed_at: serverPrev, viewed_at: new Date().toISOString() };
  },
}));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEY = 'issue-seen:alice/demo#1:alice';
const at = (minsAgo: number) => new Date(Date.now() - minsAgo * 60_000).toISOString();
const ev = (id: string, type: string, user: string, minsAgo: number, summary?: string): ChangeEvent =>
  ({ id, type, user: { username: user }, summary, createdAt: at(minsAgo) });

let root: Root; let host: HTMLDivElement;
let n = 0;
beforeEach(() => {
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
  localStorage.clear(); serverPrev = null; serverDown = false; viewCalls.length = 0; n += 1;
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

async function render(events: ChangeEvent[], staleDocs = [] as Parameters<typeof WhatsChangedBanner>[0]['staleDocs']) {
  // A distinct issue per test, so the shared in-flight view call never leaks between tests.
  const viewPath = `/repos/alice/demo/issues/${n}/view`;
  await act(async () => {
    root.render(createElement(WhatsChangedBanner, { viewPath, storageKey: 'alice/demo#1', events, staleDocs, onUpdateDoc: () => {} }));
  });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return host.textContent || '';
}

describe('WhatsChangedBanner', () => {
  it('lists other people\'s changes since the last visit, counts comments, skips own and older changes', async () => {
    serverPrev = at(60);   // last viewed an hour ago (from the server)
    const text = await render([
      ev('1', 'state_changed', 'bob', 30, 'changed the state: open → in_progress'),
      ev('2', 'labeled', 'alice', 20, 'changed labels'),            // own change → hidden
      ev('3', 'title_changed', 'carol', 120, 'edited the title'),   // before last visit → hidden
      ev('4', 'comment', 'bob', 10), ev('5', 'comment', 'carol', 5),
      ev('6', 'body_changed', 'carol', 15, 'edited the description: <very long old body> → <new body>'),
    ]);
    expect(text).toContain('What changed since you last viewed');
    expect(text).toContain('bob changed the state: open → in_progress');
    expect(text).toContain('carol edited the description');
    expect(text).not.toContain('<very long old body>');
    expect(text).not.toContain('changed labels');
    expect(text).not.toContain('edited the title');
    expect(text).toContain('2 new comments from bob, carol');
    // …and the visit was recorded server-side (no browser storage involved).
    expect(viewCalls).toEqual([`/repos/alice/demo/issues/${n}/view`]);
    expect(localStorage.getItem(KEY)).toBeNull();
  });

  it('shows the latest changes on a first visit', async () => {
    const text = await render([
      ev('c', 'created', 'bob', 500), ev('1', 'labeled', 'bob', 300, 'changed labels'),
      ev('2', 'assigned', 'bob', 200, 'changed assignees'), ev('3', 'priority_changed', 'bob', 100, 'changed the priority'),
      ev('4', 'milestoned', 'bob', 50, 'changed the milestone'),
    ]);
    expect(text).toContain('Latest changes');
    expect(text).toContain('changed the milestone');
    expect(text).not.toContain('changed labels');   // only the newest 3
    expect(text).not.toContain('created');
  });

  it('flags linked documents that moved past the pinned version', async () => {
    serverPrev = at(1);
    const text = await render([], [{ id: 'd', title: 'Checkout spec', linkedRevisionNumber: 1, currentRevisionNumber: 3 }]);
    expect(text).toContain('Checkout spec has a newer version (v3) — this issue refers to v1');
    expect(text).toContain('Update');
  });

  it('renders nothing when nothing changed', async () => {
    serverPrev = at(1);
    expect(await render([ev('1', 'labeled', 'bob', 30, 'changed labels')])).toBe('');
  });

  it('falls back to this browser\'s record when the server is unavailable', async () => {
    serverDown = true;
    localStorage.setItem(KEY, at(60));
    const text = await render([ev('1', 'state_changed', 'bob', 30, 'changed the state')]);
    expect(text).toContain('What changed since you last viewed');
    expect(text).toContain('bob changed the state');
    expect(new Date(localStorage.getItem(KEY)!).getTime()).toBeGreaterThan(Date.now() - 5_000);
  });
});
