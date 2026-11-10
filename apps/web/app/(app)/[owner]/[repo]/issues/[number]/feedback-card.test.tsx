// @vitest-environment jsdom
// The Feedback card (docs/agent-loop-plan.md, step 5): "3 of 4 addressed · 1 blocker open", each item's
// severity, what it's about and where it stands, adding feedback about a build, and the files a note carries.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const posts: { path: string; body: unknown; method?: string }[] = [];
let list: unknown;
let postResult: unknown = {};
const toasts: string[] = [];
vi.mock('sonner', () => ({ toast: { success: (m: string) => { toasts.push(m); }, error: (m: string) => { toasts.push(`ERR ${m}`); } } }));
vi.mock('@/lib/use-api', () => ({
  API_URL: 'http://api.test',
  getToken: () => 'tok',
  apiFetch: async (path: string, opts?: { method?: string; body?: string }) => {
    if (opts?.method === 'POST' || opts?.method === 'PATCH' || opts?.method === 'DELETE') { posts.push({ path, body: opts.body ? JSON.parse(opts.body) : null, method: opts.method }); return postResult; }
    return list;
  },
}));
import { FeedbackCard, type FeedbackFile, type FeedbackItemView } from './feedback-card';
import type { FeedbackType } from '@/lib/feedback-types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const now = new Date().toISOString();
const who = (u: string, type: 'human' | 'agent' = 'human') => ({ username: u, type });
const item = (x: Partial<FeedbackItemView>): FeedbackItemView => ({
  id: Math.random().toString(36).slice(2), body: '', severity: 'should', status: 'open', status_label: 'open', resolved: false,
  about: { kind: 'general', text: 'general' }, author: who('alice'), round: 2, addressed_in_round: null, addressed_by: null,
  addressed_at: null, resolved_by: null, created_at: now, ...x,
});
const T = (key: string, label: string, color: string, o: Partial<FeedbackType> = {}): FeedbackType => ({
  key, label, color, sends_back: false, blocks_closing: false, person_only_drop: false, counts_in_live: false, ...o,
});
const BUILTINS = [
  T('blocker', 'Blocker', 'red', { sends_back: true, blocks_closing: true, person_only_drop: true, counts_in_live: true }),
  T('should', 'Should', 'amber'),
  T('nit', 'Nit', 'grey'),
];
const EMPTY = { items: [], summary: { total: 0, addressed: 0, open: 0, blockers_open: 0, text: 'No feedback yet' }, about_options: { builds: [], criteria: [] } };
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
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); posts.length = 0; toasts.length = 0; postResult = {}; });
afterEach(() => { act(() => root.unmount()); host.remove(); vi.unstubAllGlobals(); });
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
    expect(posts).toEqual([{ path: '/repos/alice/demo/issues/15/feedback-items', method: 'POST', body: { body: 'Save button hidden on small screens', severity: 'blocker', artifact_id: 'b2' } }]);
    expect(onChanged).toHaveBeenCalled();
  });
  it('shows a workspace’s own type by its name and colour, wherever the note has it', async () => {
    const legal = T('legal', 'Legal', 'purple', { blocks_closing: true });
    await render({
      ...FULL,
      items: [item({ body: 'Add the privacy notice', severity: 'legal', type: legal })],
      summary: { total: 1, addressed: 0, open: 1, blockers_open: 1, text: '0 of 1 addressed · 1 blocker open' },
      types: [...BUILTINS, legal],
    });
    const chip = host.querySelector('ul[aria-label="Feedback items"] > li span')!;
    expect(chip.textContent).toBe('LEGAL');
    expect(chip.className).toContain('violet');                              // the purple tone
    expect(chip.getAttribute('title')).toBe('Blocks closing');               // what it does, on hover
  });

  it('offers the workspace’s visible types in the form and the change menu', async () => {
    const legal = T('legal', 'Legal', 'purple', { blocks_closing: true });
    await render({ ...FULL, types: [BUILTINS[1], legal] });                  // Blocker and Nit hidden here
    await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Add feedback')) as HTMLButtonElement).click(); });
    const sev = host.querySelector('form select') as HTMLSelectElement;
    expect(Array.from(sev.options).map((o) => o.value)).toEqual(['should', 'legal']);
    expect(Array.from(sev.options).map((o) => o.textContent)).toEqual(['Should — just a note', 'Legal — blocks closing']);
    expect(sev.value).toBe('should');                                        // Should is still the default
  });

  it('says it will send the work back, and adds a sending-back note as “Add & send back”', async () => {
    postResult = { sent_back: 2 };
    const onChanged = vi.fn();
    await render({ ...EMPTY, types: BUILTINS, can_send_back: true }, { onChanged });
    await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Add feedback')) as HTMLButtonElement).click(); });
    const [sev] = Array.from(host.querySelectorAll('form select')) as HTMLSelectElement[];
    const submitLabel = () => (Array.from(host.querySelectorAll('form button')).find((b) => /^Add/.test(b.textContent?.trim() ?? '')) as HTMLButtonElement).textContent?.trim();
    expect(submitLabel()).toBe('Add');                                       // Should doesn't send back
    await act(async () => { setValue(sev, 'blocker'); });
    expect(submitLabel()).toBe('Add & send back');
    expect(host.querySelector('form')!.textContent).toContain('This sends the work back to the agent and opens the next round.');
    await act(async () => { setValue(host.querySelector('form textarea') as HTMLTextAreaElement, 'Login crashes on Android 14'); });
    await act(async () => { (Array.from(host.querySelectorAll('form button')).find((b) => b.textContent?.includes('Add & send back')) as HTMLButtonElement).click(); await new Promise((r) => setTimeout(r, 0)); });
    expect(posts).toEqual([{ path: '/repos/alice/demo/issues/15/feedback-items', method: 'POST', body: { body: 'Login crashes on Android 14', severity: 'blocker' } }]);
    expect(toasts).toContain('Feedback added — sent back for round 2');
    expect(onChanged).toHaveBeenCalled();
  });

  it('says a sending-back note will simply join the round that is running when nothing waits for review', async () => {
    await render({ ...EMPTY, types: BUILTINS, can_send_back: false });
    await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Add feedback')) as HTMLButtonElement).click(); });
    await act(async () => { setValue(host.querySelector('form select') as HTMLSelectElement, 'blocker'); });
    expect(host.querySelector('form')!.textContent).toContain('joins the round that’s running');
    expect(Array.from(host.querySelectorAll('form button')).some((b) => b.textContent?.includes('send back'))).toBe(false);
  });
  describe('files on a note', () => {
    const file = (id: string, filename: string, size = 2048): FeedbackFile => ({ id, filename, content_type: 'text/markdown', size, is_image: false, url: `/api/v1/repos/alice/demo/attachments/${id}/download` });
    const withFiles = (x: Partial<FeedbackItemView>) => ({
      ...EMPTY, types: BUILTINS, summary: { total: 1, addressed: 0, open: 1, blockers_open: 0, text: '0 of 1 addressed' },
      items: [item({ body: 'Follow the brief', ...x })],
    });
    const openForm = async () => { await act(async () => { (Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.includes('Add feedback')) as HTMLButtonElement).click(); }); };
    const pick = async (names: string[]) => {
      const input = host.querySelector('form input[type="file"]') as HTMLInputElement;
      Object.defineProperty(input, 'files', { configurable: true, value: names.map((n) => new File(['# hi'], n, { type: 'text/markdown' })) });
      await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); await new Promise((r) => setTimeout(r, 0)); });
    };
    const uploaded = (n: number) => ({ ok: true, status: 201, json: async () => ({ id: `f${n}`, filename: `brief-${n}.md`, is_image: false, url: `/u/${n}`, size: 1200 }) });
    const submitBtn = () => Array.from(host.querySelectorAll('form button')).find((b) => b.textContent?.trim() === 'Add') as HTMLButtonElement;

    it('shows a note’s files as links with their size', async () => {
      await render(withFiles({ attachments: [file('f1', 'brief.md', 2048), file('f2', 'crash.log', 3 * 1024 * 1024)] }));
      const chips = Array.from(host.querySelectorAll('ul[aria-label="Attached files"] > li'));
      expect(chips.map((c) => c.textContent)).toEqual(['brief.md2 KB', 'crash.log3.0 MB']);
      const link = chips[0].querySelector('a')!;
      expect(link.getAttribute('href')).toBe('/api/v1/repos/alice/demo/attachments/f1/download');
      expect(link.getAttribute('target')).toBe('_blank');
      expect(host.querySelector('ul[aria-label="Attached files"] button')).toBeNull();      // not theirs: no remove
    });

    it('shows nothing extra on a note without files', async () => {
      await render(withFiles({ attachments: [] }));
      expect(host.querySelector('ul[aria-label="Attached files"]')).toBeNull();
    });

    it('lets the note’s author take a file off — nothing else changes', async () => {
      await render(withFiles({ attachments: [file('f1', 'brief.md'), file('f2', 'crash.log')], can_remove_files: true }));
      const remove = host.querySelector('button[aria-label="Remove crash.log"]') as HTMLButtonElement;
      expect(remove).not.toBeNull();
      await act(async () => { remove.click(); await new Promise((r) => setTimeout(r, 0)); });
      const id = (list as { items: FeedbackItemView[] }).items[0].id;
      expect(posts).toEqual([{ path: `/repos/alice/demo/issues/15/feedback-items/${id}/attachments/f2`, method: 'DELETE', body: null }]);
      expect(toasts).toContain('File removed from the note');
    });

    it('has no remove button on a closed issue', async () => {
      await render(withFiles({ attachments: [file('f1', 'brief.md')], can_remove_files: true }), { closed: true });
      expect(host.querySelector('ul[aria-label="Attached files"]')).not.toBeNull();         // still shown…
      expect(host.querySelector('ul[aria-label="Attached files"] button')).toBeNull();      // …but not removable
    });

    it('offers plain files in the Add feedback form — no “From Atlas”', async () => {
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      const labels = Array.from(host.querySelectorAll('form button')).map((b) => b.textContent?.trim());
      expect(labels).toContain('Attach files');
      expect(labels).not.toContain('From Atlas');
      expect(host.querySelector('form')!.textContent).toContain('up to 5 files');
    });

    it('uploads what is picked and sends the file ids with the note', async () => {
      const fetchMock = vi.fn().mockResolvedValueOnce(uploaded(1)).mockResolvedValueOnce(uploaded(2));
      vi.stubGlobal('fetch', fetchMock);
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      await pick(['brief-1.md', 'brief-2.md']);
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/v1/repos/alice/demo/attachments');
      expect(host.querySelector('form')!.textContent).toContain('brief-1.md');
      await act(async () => { setValue(host.querySelector('form textarea') as HTMLTextAreaElement, 'Please follow the attached brief'); });
      await act(async () => { submitBtn().click(); await new Promise((r) => setTimeout(r, 0)); });
      expect(posts).toEqual([{ path: '/repos/alice/demo/issues/15/feedback-items', method: 'POST',
        body: { body: 'Please follow the attached brief', severity: 'should', attachment_ids: ['f1', 'f2'] } }]);
    });

    it('lets a picked file be taken off before the note is added', async () => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(uploaded(1)).mockResolvedValueOnce(uploaded(2)));
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      await pick(['a.md', 'b.md']);
      await act(async () => { (host.querySelector('button[aria-label="Remove brief-1.md"]') as HTMLButtonElement).click(); });
      await act(async () => { setValue(host.querySelector('form textarea') as HTMLTextAreaElement, 'Only the second'); });
      await act(async () => { submitBtn().click(); await new Promise((r) => setTimeout(r, 0)); });
      expect((posts[0].body as { attachment_ids: string[] }).attachment_ids).toEqual(['f2']);
    });

    it('holds Add while a file is still going up', async () => {
      let finish!: (v: unknown) => void;
      vi.stubGlobal('fetch', vi.fn().mockReturnValueOnce(new Promise((r) => { finish = r; })));
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      await act(async () => { setValue(host.querySelector('form textarea') as HTMLTextAreaElement, 'Waiting on the upload'); });
      expect(submitBtn().disabled).toBe(false);
      await pick(['big.md']);
      expect(submitBtn().disabled).toBe(true);
      await act(async () => { finish(uploaded(1)); await new Promise((r) => setTimeout(r, 0)); });
      expect(submitBtn().disabled).toBe(false);
    });

    it('takes at most 5 files and says so when more are picked', async () => {
      const fetchMock = vi.fn().mockImplementation(async () => uploaded(fetchMock.mock.calls.length));
      vi.stubGlobal('fetch', fetchMock);
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      await pick(['1.md', '2.md', '3.md', '4.md', '5.md', '6.md', '7.md']);
      expect(fetchMock).toHaveBeenCalledTimes(5);
      expect(host.querySelector('form')!.textContent).toContain('up to 5 files — the rest were left out');
      const attach = Array.from(host.querySelectorAll('form button')).find((b) => b.textContent?.includes('Attach files')) as HTMLButtonElement;
      expect(attach.disabled).toBe(true);                                                    // full
    });

    it('leaves the note as it was when an upload is refused, and keeps the files that went up', async () => {
      vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(uploaded(1)).mockResolvedValueOnce({ ok: false, status: 400, json: async () => ({ detail: 'Programs can’t be attached' }) }));
      await render({ ...EMPTY, types: BUILTINS });
      await openForm();
      await pick(['ok.md', 'setup.exe']);
      expect(host.querySelector('form')!.textContent).toContain('Programs can’t be attached');
      expect(host.querySelector('form')!.textContent).toContain('brief-1.md');               // the good one stays
      expect(posts).toEqual([]);
    });
  });
});
