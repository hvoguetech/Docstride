// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';
import { WhatsChangedBanner, type ChangeEvent } from './whats-changed-banner';

vi.mock('@/lib/use-current-user', () => ({ useCurrentUser: () => ({ user: { username: 'alice' } }) }));

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const KEY = 'issue-seen:alice/demo#1:alice';
const at = (minsAgo: number) => new Date(Date.now() - minsAgo * 60_000).toISOString();
const ev = (id: string, type: string, user: string, minsAgo: number, summary?: string): ChangeEvent =>
  ({ id, type, user: { username: user }, summary, createdAt: at(minsAgo) });

let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); localStorage.clear(); });
afterEach(() => { act(() => root.unmount()); host.remove(); });

function render(events: ChangeEvent[], staleDocs = [] as Parameters<typeof WhatsChangedBanner>[0]['staleDocs']) {
  act(() => root.render(createElement(WhatsChangedBanner, { storageKey: 'alice/demo#1', events, staleDocs, onUpdateDoc: () => {} })));
  return host.textContent || '';
}

describe('WhatsChangedBanner', () => {
  it('lists other people\'s changes since the last visit, counts comments, skips own and older changes', () => {
    localStorage.setItem(KEY, at(60));   // last viewed an hour ago
    const text = render([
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
    // …and this visit becomes the new baseline.
    expect(new Date(localStorage.getItem(KEY)!).getTime()).toBeGreaterThan(Date.now() - 5_000);
  });

  it('shows the latest changes on a first visit', () => {
    const text = render([
      ev('c', 'created', 'bob', 500), ev('1', 'labeled', 'bob', 300, 'changed labels'),
      ev('2', 'assigned', 'bob', 200, 'changed assignees'), ev('3', 'priority_changed', 'bob', 100, 'changed the priority'),
      ev('4', 'milestoned', 'bob', 50, 'changed the milestone'),
    ]);
    expect(text).toContain('Latest changes');
    expect(text).toContain('changed the milestone');
    expect(text).not.toContain('changed labels');   // only the newest 3
    expect(text).not.toContain('created');
  });

  it('flags linked documents that moved past the pinned version', () => {
    localStorage.setItem(KEY, at(1));
    const text = render([], [{ id: 'd', title: 'Checkout spec', linkedRevisionNumber: 1, currentRevisionNumber: 3 }]);
    expect(text).toContain('Checkout spec has a newer version (v3) — this issue refers to v1');
    expect(text).toContain('Update');
  });

  it('renders nothing when nothing changed', () => {
    localStorage.setItem(KEY, at(1));
    expect(render([ev('1', 'labeled', 'bob', 30, 'changed labels')])).toBe('');
  });
});
