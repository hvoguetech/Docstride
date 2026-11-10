// @vitest-environment jsdom
// Settings › Feedback types: the built-in types and what each does, adding a type (its key comes from its name),
// the "sends the work back also blocks closing" rule, hide / show, delete only for an unused custom type, and
// a read-only view for people who can't change them.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

type T = { key: string; label: string; color: string; is_builtin: boolean; hidden: boolean; sends_back: boolean; blocks_closing: boolean;
  person_only_drop: boolean; counts_in_live: boolean; used: number; can_delete: boolean };
const t = (key: string, label: string, color: string, o: Partial<T> = {}): T => ({
  key, label, color, is_builtin: false, hidden: false, sends_back: false, blocks_closing: false, person_only_drop: false,
  counts_in_live: false, used: 0, can_delete: !o.is_builtin && !o.used, ...o,
});
const BUILTINS = () => [
  t('blocker', 'Blocker', 'red', { is_builtin: true, sends_back: true, blocks_closing: true, person_only_drop: true, counts_in_live: true, used: 4 }),
  t('should', 'Should', 'amber', { is_builtin: true, used: 2 }),
  t('nit', 'Nit', 'grey', { is_builtin: true }),
];

const h = vi.hoisted(() => ({
  server: { types: [] as unknown[], can_manage: true },
  calls: [] as { path: string; method: string; body?: Record<string, unknown> }[],
  failWith: null as null | string,
  toasts: { success: [] as string[], error: [] as string[] },
}));
const payload = () => ({ types: h.server.types, can_manage: h.server.can_manage });

vi.mock('next/navigation', () => ({ useParams: () => ({ slug: 'acme' }) }));
vi.mock('sonner', () => ({ toast: { success: (m: string) => h.toasts.success.push(m), error: (m: string) => h.toasts.error.push(m) } }));
vi.mock('@/lib/use-api', async () => {
  const React = await import('react');
  return {
    apiFetch: async (path: string, opts?: { method?: string; body?: string }) => {
      h.calls.push({ path, method: opts?.method ?? 'GET', body: opts?.body ? JSON.parse(opts.body) : undefined });
      if (h.failWith) throw new Error(h.failWith);
      return payload();
    },
    useApi: () => {
      const [data, setData] = React.useState(payload());
      const refetch = React.useCallback(async () => { setData(payload()); }, []);
      return { data, loading: false, error: null, refetch };
    },
  };
});
import FeedbackTypesPage from './page';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root; let host: HTMLDivElement;
beforeEach(() => {
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
  h.calls.length = 0; h.failWith = null; h.toasts.success.length = 0; h.toasts.error.length = 0;
  h.server.types = BUILTINS(); h.server.can_manage = true;
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const open = async () => { await act(async () => { root.render(createElement(FeedbackTypesPage)); }); await settle(); };
const byLabel = (label: string) => Array.from(host.querySelectorAll('button')).find((b) => b.getAttribute('aria-label') === label || (b.textContent ?? '').trim() === label) as HTMLButtonElement | undefined;
const click = async (label: string) => { const b = byLabel(label); expect(b, `button “${label}”`).toBeTruthy(); await act(async () => { b!.click(); }); await settle(); };
const rows = () => Array.from(host.querySelectorAll('ul[aria-label="Feedback types"] > li')).map((li) => li.textContent ?? '');
const setText = (el: HTMLInputElement, v: string) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};
const checkbox = (name: RegExp) => Array.from(host.querySelectorAll('input[type="checkbox"]')).find((c) => name.test(host.querySelector(`label[for="${c.id}"]`)?.textContent ?? '')) as HTMLInputElement;

describe('Feedback types settings', () => {
  it('lists the built-in types in order, saying what each does and how many notes use it', async () => {
    await open();
    const r = rows();
    expect(r).toHaveLength(3);
    expect(r[0]).toMatch(/^Blocker.*Sends the work back · only a person can drop it · counts in Agents live.*Built in.*4 notes/);
    expect(r[1]).toMatch(/^Should.*Just a note.*Built in.*2 notes/);
    expect(r[2]).toMatch(/^Nit.*Just a note.*Built in.*0 notes/);
  });

  it('adds a type: the key comes from the name and the chosen behaviours are sent', async () => {
    await open();
    await click('New type');
    const form = host.querySelector('form[aria-label="New feedback type"]') as HTMLFormElement;
    await act(async () => { setText(form.querySelector('input[type="text"], input:not([type])') as HTMLInputElement, 'Design review'); });
    await act(async () => { (form.querySelector('button[aria-label="Purple"]') as HTMLButtonElement).click(); });
    await act(async () => { checkbox(/Counts in Agents live/).click(); });
    await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    await settle();
    const post = h.calls.find((c) => c.method === 'POST')!;
    expect(post.path).toBe('/workspaces/acme/feedback-types');
    expect(post.body).toEqual({ key: 'design_review', label: 'Design review', color: 'purple', sends_back: false, blocks_closing: false,
      person_only_drop: false, counts_in_live: true });
    expect(h.toasts.success).toContain('Added Design review');
  });

  it('gives a new type a key nobody has yet', async () => {
    h.server.types = [...BUILTINS(), t('design_review', 'Design review', 'blue')];
    await open();
    await click('New type');
    const form = host.querySelector('form[aria-label="New feedback type"]') as HTMLFormElement;
    await act(async () => { setText(form.querySelector('input') as HTMLInputElement, 'Design Review!'); });
    await act(async () => { form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })); });
    await settle();
    expect(h.calls.find((c) => c.method === 'POST')!.body).toMatchObject({ key: 'design_review2', label: 'Design Review!' });
  });

  it('turning on “sends the work back” turns on and locks “blocks closing”', async () => {
    await open();
    await click('New type');
    const sends = checkbox(/Sends the work back/);
    const blocks = checkbox(/Blocks closing/);
    expect(blocks.checked).toBe(false);
    await act(async () => { sends.click(); });
    expect(sends.checked).toBe(true);
    expect(blocks.checked).toBe(true);
    expect(blocks.disabled).toBe(true);
    expect(host.textContent).toContain('On, because it sends the work back');
    await act(async () => { sends.click(); });                    // and back off
    expect(blocks.disabled).toBe(false);
  });

  it('edits a built-in (no delete for it) and saves the changes', async () => {
    await open();
    await click('Edit Should');
    expect(byLabel('Delete')).toBeUndefined();                    // a built-in can be hidden, never deleted
    const name = host.querySelector('input') as HTMLInputElement;
    expect(name.value).toBe('Should');
    await act(async () => { setText(name, 'Needs fixing'); });
    await act(async () => { checkbox(/Blocks closing/).click(); });
    await click('Save changes');
    const patch = h.calls.find((c) => c.method === 'PATCH')!;
    expect(patch.path).toBe('/workspaces/acme/feedback-types/should');
    expect(patch.body).toMatchObject({ label: 'Needs fixing', blocks_closing: true, sends_back: false, color: 'amber' });
  });

  it('hides and shows a type, but keeps at least one visible', async () => {
    h.server.types = [BUILTINS()[0], { ...BUILTINS()[1], hidden: true }, { ...BUILTINS()[2], hidden: true }];
    await open();
    expect(rows()[1]).toContain('Hidden');
    expect(byLabel('Hide Blocker')!.disabled).toBe(true);        // the last visible one
    await click('Show Should');
    expect(h.calls.find((c) => c.method === 'PATCH')).toMatchObject({ path: '/workspaces/acme/feedback-types/should', body: { hidden: false } });
    expect(h.toasts.success).toContain('Should is back in the list');
  });

  it('deletes a custom type nobody has used, after asking; one in use can only be hidden', async () => {
    h.server.types = [...BUILTINS(), t('legal', 'Legal', 'purple'), t('style', 'Style', 'blue', { used: 3 })];
    await open();
    await click('Edit Style');
    expect(byLabel('Delete')!.disabled).toBe(true);
    expect(host.textContent).toContain('3 notes use it — hide it instead of deleting.');
    await click('Close Style');
    await click('Edit Legal');
    await click('Delete');
    expect(host.textContent).toContain('Delete Legal?');
    expect(h.calls.some((c) => c.method === 'DELETE')).toBe(false);   // nothing yet — it asked first
    await click('Keep it');
    await click('Delete');
    await click('Yes, delete');
    expect(h.calls.find((c) => c.method === 'DELETE')!.path).toBe('/workspaces/acme/feedback-types/legal');
    expect(h.toasts.success).toContain('Deleted Legal');
  });

  it('shows the server’s message when a change is refused', async () => {
    await open();
    await click('Edit Nit');
    h.failWith = 'Keep at least one type visible';
    await click('Save changes');
    expect(h.toasts.error).toContain('Keep at least one type visible');
  });

  it('is read-only for someone who can’t manage types', async () => {
    h.server.can_manage = false;
    await open();
    expect(rows()).toHaveLength(3);
    expect(host.textContent).toContain('Only the workspace owner or an admin can change feedback types.');
    expect(byLabel('New type')).toBeUndefined();
    expect(byLabel('Edit Blocker')).toBeUndefined();
    expect(byLabel('Hide Blocker')).toBeUndefined();
  });
});
