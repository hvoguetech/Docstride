// @vitest-environment jsdom
// Builds & reports in the Files card (docs/agent-loop-plan.md, step 4).
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const calls: string[] = [];
let detail: { download_url: string | null } = { download_url: 'https://store.example/app.apk?sig=1' };
vi.mock('@/lib/use-api', () => ({
  apiFetch: async (path: string) => { calls.push(path); return detail; },
  API_URL: 'http://api', getToken: () => 'tok',
}));
import { BuildsList, type BuildView } from './builds-list';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
const now = new Date().toISOString();
const base = { label: null, url: null, phase: 'build', built_from: { commit: '5e1f0c2a9d', pr: 51, inputs: null }, produced_by: { username: 'builder-agent', type: 'agent' as const },
  read_by: [] as string[], checks: [] as BuildView['checks'], created_at: now, download_path: null, size_bytes: 6604 };
const BUILDS: BuildView[] = [
  { ...base, id: 'b2', kind: 'apk', kind_label: 'APK', name: 'app-release.apk', is_file: true, build_number: 2, round: 2, status: 'ready',
    sha256: '8fbc0000000000000000000000000000000000000000000000000000000dc94', read_by: ['tester-agent', 'alice'],
    checks: [{ id: 'c2', kind: 'device_test', kind_label: 'device test', status: 'pass', by: 'tester-agent', at: now }], download_path: '/repos/a/b/issues/1/builds/b2/file' },
  { ...base, id: 'pv', kind: 'preview_url', kind_label: 'Preview', name: 'Web preview', label: 'Web preview', url: 'https://pr-51.example.dev', is_file: false,
    build_number: 1, round: 2, status: 'ready', sha256: null, size_bytes: null },
  { ...base, id: 'b1', kind: 'apk', kind_label: 'APK', name: 'app-release.apk', is_file: true, build_number: 1, round: 1, status: 'superseded', sha256: null,
    checks: [{ id: 'c1', kind: 'device_test', kind_label: 'device test', status: 'fail', by: 'tester-agent', at: now }] },
];

let root: Root; let host: HTMLDivElement;
beforeEach(() => { host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host); calls.length = 0; });
afterEach(() => { act(() => root.unmount()); host.remove(); });
const render = (onRead = () => {}) => act(() => { root.render(createElement(BuildsList, { owner: 'alice', repo: 'demo', issueNumber: 15, builds: BUILDS, onRead })); });
const items = () => Array.from(host.querySelectorAll('li')).map((li) => li.textContent ?? '');

describe('BuildsList', () => {
  it('shows each build with where it came from, its size, sha256, readers and latest check', () => {
    render();
    const [b2, preview, b1] = items();
    expect(b2).toContain('build #2');
    expect(b2).toContain('round 2');
    expect(b2).toContain('Built from 5e1f0c2 (PR #51) by builder-agent');
    expect(b2).toContain('6 KB');
    expect(b2).toContain('sha256 8fbc…dc94');
    expect(b2).toContain('read by tester-agent, alice');
    expect(b2).toContain('device test pass');
    expect(b1).toContain('superseded');
    expect(b1).toContain('device test fail');
    expect(preview).not.toContain('build #');          // a preview isn't a numbered build
    expect(host.querySelector('a[aria-label="Open Web preview (opens in a new tab)"]')?.getAttribute('href')).toBe('https://pr-51.example.dev');
  });

  it('downloads through the API so the read is logged, then opens the signed link', async () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    const onRead = vi.fn();
    render(onRead);
    const dl = host.querySelector<HTMLButtonElement>('button[aria-label="Download app-release.apk build #2"]')!;
    await act(async () => { dl.click(); await new Promise((r) => setTimeout(r, 0)); });
    expect(calls).toEqual(['/repos/alice/demo/issues/15/builds/b2']);
    expect(open).toHaveBeenCalledWith('https://store.example/app.apk?sig=1', '_blank', 'noopener');
    expect(onRead).toHaveBeenCalled();
    open.mockRestore();
  });
});
