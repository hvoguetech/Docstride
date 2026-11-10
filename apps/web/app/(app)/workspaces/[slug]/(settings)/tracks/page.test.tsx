// @vitest-environment jsdom
// Settings › Tracks & phases — the stale-save warning. Saving phases sends the track's version stamp
// (`expected_updated_at`); if someone else saved meanwhile the API answers 409 `track_changed` and the page shows
// a banner that keeps the person's edits, pauses Save, and offers "Reload their version" or "Save mine anyway".
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const h = vi.hoisted(() => ({
  server: { track: null as unknown },                         // what GET /tracks returns right now
  puts: [] as { path: string; body: { phases: { label: string }[]; expected_updated_at?: string } }[],
  gets: 0,
  refetches: 0,
  putResult: (() => ({})) as () => unknown,                   // a function that returns a value or throws
  toasts: { success: [] as string[], error: [] as string[] },
}));
const payload = () => ({ tracks: [h.server.track], projects: [], builtin_phases: [], suggestions: { artifact: [], check: [], owner_kinds: [] }, round_check_in_after: 3 });

vi.mock('next/navigation', () => ({ useParams: () => ({ slug: 'acme' }) }));
vi.mock('sonner', () => ({ toast: { success: (m: string) => h.toasts.success.push(m), error: (m: string) => h.toasts.error.push(m) } }));
vi.mock('@/lib/use-api', async () => {
  const React = await import('react');
  return {
    apiFetch: async (path: string, opts?: { method?: string; body?: string }) => {
      if (opts?.method === 'PUT') { h.puts.push({ path, body: JSON.parse(opts.body ?? '{}') }); return h.putResult(); }
      h.gets += 1;
      return payload();
    },
    useApi: () => {
      const [data, setData] = React.useState(payload());
      const refetch = React.useCallback(async () => { h.refetches += 1; setData(payload()); }, []);
      return { data, loading: false, error: null, refetch };
    },
  };
});
import TracksPage from './page';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const phase = (key: string, label: string) => ({ key, label, owner: { kind: 'agent_role', role: 'developer' } });
const track = (stamp: string, labels: string[]) => ({
  id: 't1', key: 'docs', label: 'Docs', is_default: true, sort: 0, parent_track_id: null, parent: null, children: [],
  updated_at: stamp, phases: labels.map((l) => phase(l.toLowerCase().replace(/\s+/g, '_'), l)),
});
const trackChanged = () => Object.assign(new Error('Someone else changed this track while you were editing it. Reload to see their version.'), { status: 409, code: 'track_changed' });

let root: Root; let host: HTMLDivElement;
beforeEach(() => {
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
  h.puts.length = 0; h.gets = 0; h.refetches = 0; h.toasts.success.length = 0; h.toasts.error.length = 0;
  h.putResult = () => ({});
  h.server.track = track('2026-11-06T09:00:00.000001+00:00', ['Implement', 'Review']);
});
afterEach(() => { act(() => root.unmount()); host.remove(); });

const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const open = async () => { await act(async () => { root.render(createElement(TracksPage)); }); await settle(); };
const button = (name: string) => Array.from(host.querySelectorAll('button')).find((b) => (b.textContent ?? '').trim() === name) as HTMLButtonElement | undefined;
const click = async (name: string) => { const b = button(name); expect(b, `button “${name}”`).toBeTruthy(); await act(async () => { b!.click(); }); await settle(); };
const nameInput = (n: number) => host.querySelector(`input[aria-label="Phase ${n} name"]`) as HTMLInputElement;
const setValue = (el: HTMLInputElement, v: string) => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, v);
  el.dispatchEvent(new Event('input', { bubbles: true }));
};
const edit = async (n: number, v: string) => { await act(async () => { setValue(nameInput(n), v); }); };
const banner = () => host.querySelector('[role="alert"]');

describe('Tracks & phases — stale save', () => {
  it('sends the version stamp the page loaded with the save', async () => {
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    expect(h.puts).toHaveLength(1);
    expect(h.puts[0].path).toBe('/workspaces/acme/tracks/t1/phases');
    expect(h.puts[0].body.expected_updated_at).toBe('2026-11-06T09:00:00.000001+00:00');
    expect(h.puts[0].body.phases.map((p) => p.label)).toEqual(['Implement', 'Peer review']);
    expect(banner()).toBeNull();
    expect(h.toasts.success).toEqual(['Saved the Docs phases']);
  });

  it('shows a banner, keeps the edits and pauses Save when someone else saved first', async () => {
    h.putResult = () => { throw trackChanged(); };
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    const b = banner();
    expect(b?.textContent).toContain('Someone else changed this track while you were editing it.');
    expect(b?.textContent).toContain('Your edits are still here.');
    expect(button('Reload their version')).toBeTruthy();
    expect(button('Save mine anyway')).toBeTruthy();
    expect(nameInput(2).value).toBe('Peer review');                    // nothing the person typed is lost
    expect(button('Save phases')!.disabled).toBe(true);                // Save waits for the choice
    expect(host.textContent).toContain('Save is paused until you choose.');
    expect(h.toasts.error).toEqual([]);                                // a banner, not a red toast
  });

  it('“Reload their version” replaces the editor with what is saved now', async () => {
    h.putResult = () => { throw trackChanged(); };
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    h.server.track = track('2026-11-06T09:05:00.000002+00:00', ['Implement', 'Legal review', 'Review']);   // their save
    await click('Reload their version');
    expect(banner()).toBeNull();
    expect(h.refetches).toBe(1);
    expect(Array.from(host.querySelectorAll('input[aria-label$=" name"]')).map((i) => (i as HTMLInputElement).value))
      .toEqual(['Implement', 'Legal review', 'Review']);
    expect(button('Save phases')!.disabled).toBe(true);                // nothing to save again
  });

  it('“Save mine anyway” re-reads the stamp and saves the person’s list over it', async () => {
    let first = true;
    h.putResult = () => { if (first) { first = false; throw trackChanged(); } return {}; };
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    h.server.track = track('2026-11-06T09:05:00.000002+00:00', ['Implement', 'Legal review', 'Review']);   // their save
    await click('Save mine anyway');
    expect(h.gets).toBe(1);                                            // it looked at the track again first
    expect(h.puts).toHaveLength(2);
    expect(h.puts[1].body.expected_updated_at).toBe('2026-11-06T09:05:00.000002+00:00');   // the newest stamp
    expect(h.puts[1].body.phases.map((p) => p.label)).toEqual(['Implement', 'Peer review']);   // the person's list
    expect(banner()).toBeNull();
    expect(h.toasts.success).toEqual(['Saved the Docs phases']);
  });

  it('a third change meanwhile brings the banner back instead of overwriting', async () => {
    h.putResult = () => { throw trackChanged(); };                      // every save is refused
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    await click('Save mine anyway');
    expect(banner()).not.toBeNull();
    expect(nameInput(2).value).toBe('Peer review');
  });

  it('other errors are still shown as an error toast, without the banner', async () => {
    h.putResult = () => { throw Object.assign(new Error('Phase keys must be unique'), { status: 422 }); };
    await open();
    await edit(2, 'Peer review');
    await click('Save phases');
    expect(banner()).toBeNull();
    expect(h.toasts.error).toEqual(['Phase keys must be unique']);
  });
});
