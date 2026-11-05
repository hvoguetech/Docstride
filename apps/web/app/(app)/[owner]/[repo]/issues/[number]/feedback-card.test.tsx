// @vitest-environment jsdom
// The Feedback card (docs/agent-loop-plan.md, step 5): "3 of 4 addressed · 1 blocker open", each item's
// severity, what it's about and where it stands, and adding feedback about a build.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const posts: { path: string; body: unknown }[] = [];
let list: unknown;
vi.mock('@/lib/use-api', () => ({
  apiFetch: async (path: string, opts?: { method?: string; body?: string }) => {
    if (opts?.method === 'POST') { posts.push({ path, body: JSON.parse(opts.body ?? '{}') }); return {}; }
    return list;
  },
}));
import { FeedbackCard, type FeedbackItemView } from './feedback-card';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const now = new Date().toISOString();
const who = (u: string, type: 'human' | 'agent' = 'human') => ({ username: u, type });
const item = (x: Partial<FeedbackItemView>): FeedbackItemView => ({
  id: Math.random().toString(36).slice(2), body: '', severity: 'should', status: 'open', status_label: 'open', resolved: false,
  about: { kind: 'general', text: 'general' }, author: who('alice'), round: 2, addressed_in_round: null, addressed_by: null,
  addressed_at: null, resolved_by: null, created_at: now, ...x,
});
const FULL = {
  items: [
    item({ body: 'Crash on Pixel 8 with a work account', severity: 'blocker', about: { kind: 'artifact', text: 'APK build #2', artifact_id: 'b2' }, author: who('tester-agent', 'agent'), round: 3 }),
    item({ body: 'Cache the profile picture', status: 'wont_fix', status_label: 'won’t fix', resolved: true, addressed_by: who('coder-agent', 'agent'), resolved_by: { note: 'out of scope — follow-up #19' } }),
    item({ body: 'Say “Continue with Google”', status: 'addressed', status_label: 'addressed', resolved: true, about: { kind: 'ac', text: 'AC-1', ac_ref: 'AC-1' }, round: 1,
      addressed_in_round: 2, addressed_by: who('coder-agent', 'agent'), resolved_by: { commit: 'a1b2c3d4e5', pr: 14 } }),
    item({ body: 'Typo in the toast', severity: 'nit', status: 'addressed', status_label: 'addressed', resolved: true, about: { kind: 'file', text: 'src/auth/google.ts:42', file: 'src/auth/google.ts', line: 42 },
      addressed_in_round: 2, addressed_by: who('coder-agent', 'agent'), resolved_by: { pr: 14 } }),
  ],
  summary: { total: 4, addressed: 3, open: 1, blockers_open: 1, text: '3 of 4 addressed · 1 blocker open' },
  about_options: { builds: [{ id: 'b2', text: 'APK build #2' }], criteria: [{ id: 'ac1', ref: 'AC-1', text: 'Google button' }] },
};

let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); posts.length = 0; });
afterEach(() => { act(() => root.unmount()); host.remove(); });
async function render(data: unknown, props: { closed?: boolean; onChanged?: () => void } = {}) {
  list = data;
  await act(async () => { root.render(createElement(FeedbackCard, { owner: 'alice', repo: 'demo', issueNumber: 15, ...props })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
}
const setValue = (el: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement, v: string) => {
  const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }));
};

describe('FeedbackCard', () => {
  it('summarises and lists each item with severity, what it’s about and how it was resolved', async () => {
    await render(FULL);
    const text = host.textContent ?? '';
    expect(text).toContain('3 of 4 addressed');
    expect(text).toContain('1 blocker open');
    const rows = Array.from(host.querySelectorAll('ul[aria-label="Feedback items"] > li')).map((li) => li.textContent ?? '');
    expect(rows[0]).toMatch(/^BLOCKER.*Crash on Pixel 8.*APK build #2.*tester-agent · round 3.*open/);
    expect(rows[1]).toContain('coder-agent: out of scope — follow-up #19');   // (the quotes come from <q>)
    expect(rows[1]).toContain('won’t fix');
    expect(rows[2]).toContain('alice · round 1 · addressed in round 2 by coder-agent · a1b2c3d · PR #14');
    expect(rows[3]).toMatch(/^NIT.*src\/auth\/google\.ts:42/);
  });

  it('shows a one-line empty state with Add feedback, and nothing on a closed issue without feedback', async () => {
    const empty = { items: [], summary: { total: 0, addressed: 0, open: 0, blockers_open: 0, text: 'No feedback yet' }, about_options: { builds: [], criteria: [] } };
    await render(empty);
    expect(host.textContent).toContain('Nothing to change yet');
    expect(host.querySelector('button')?.textContent).toContain('Add feedback');
    await render(empty, { closed: true });
    expect(host.textContent).toBe('');
  });

  it('adds feedback about a build with a severity', async () => {
    const onChanged = vi.fn();
    await render(FULL, { onChanged });
    const add = Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Add feedback'))!;
    await act(async () => { add.click(); });
    const [sev, about] = Array.from(host.querySelectorAll('form select')) as HTMLSelectElement[];
    const body = host.querySelector('form textarea') as HTMLTextAreaElement;
    expect(document.activeElement).toBe(body);                             // focus goes to the text
    await act(async () => { setValue(sev, 'blocker'); setValue(about, 'build:b2'); setValue(body, 'Save button hidden on small screens'); });
    const submit = Array.from(host.querySelectorAll('form button')).find((b) => b.textContent?.trim() === 'Add') as HTMLButtonElement;
    await act(async () => { submit.click(); await new Promise((r) => setTimeout(r, 0)); });
    expect(posts).toEqual([{ path: '/repos/alice/demo/issues/15/feedback-items', body: { body: 'Save button hidden on small screens', severity: 'blocker', artifact_id: 'b2' } }]);
    expect(onChanged).toHaveBeenCalled();
  });
});
