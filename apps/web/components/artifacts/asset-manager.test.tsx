// @vitest-environment jsdom
// Deleting an artifact asks first, in the app's own confirmation dialog — not the browser's window.confirm popup.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const m = vi.hoisted(() => ({
  assets: [] as unknown[],
  apiFetch: vi.fn(async () => ({})),
  invalidate: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
}));
vi.mock('sonner', () => ({ toast: m.toast }));
vi.mock('@tanstack/react-query', () => ({ useQueryClient: () => ({ invalidateQueries: m.invalidate }) }));
vi.mock('@/lib/api-query', () => ({ useApiQuery: () => ({ data: m.assets, isLoading: false }) }));
vi.mock('@/lib/use-api', () => ({ apiFetch: m.apiFetch, API_URL: 'http://api', getToken: () => 'tok' }));
import { AssetManager } from './asset-manager';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const ART = {
  id: 'a1', owner_type: 'issue', name: 'app-release.apk', kind: 'apk', platform: 'android', upload_state: 'ready',
  size_bytes: 2048, is_public: false, download_url: '/api/v1/x/download', download_count: 0, created_at: new Date().toISOString(),
};

let root: Root; let host: HTMLDivElement; let nativeConfirm: ReturnType<typeof vi.fn>;
beforeEach(() => {
  m.assets = [ART]; m.apiFetch.mockClear(); m.invalidate.mockClear(); m.toast.success.mockClear(); m.toast.error.mockClear();
  nativeConfirm = vi.fn(() => true);
  vi.stubGlobal('confirm', nativeConfirm);
  window.confirm = nativeConfirm as unknown as typeof window.confirm;
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; vi.unstubAllGlobals(); });

const render = (compact: boolean) => act(() => {
  root.render(createElement(AssetManager, { owner: 'alice', repo: 'demo', ownerType: 'issue', ownerRef: 7, compact }));
});
const deleteButton = () => host.querySelector('button[title="Delete"]') as HTMLButtonElement;
const dialog = () => document.querySelector('[role="dialog"]') as HTMLElement | null;
const dialogButton = (label: string) => Array.from(dialog()!.querySelectorAll('button')).find((b) => b.textContent?.trim() === label) as HTMLButtonElement;

describe.each([['the issue page’s compact list', true], ['the full list', false]])('deleting an artifact, %s', (_name, compact) => {
  it('opens the app’s confirmation dialog with a message, and does not use the browser popup or delete yet', () => {
    render(compact);
    expect(dialog()).toBeNull();
    act(() => { deleteButton().click(); });
    const d = dialog();
    expect(d).not.toBeNull();
    expect(d!.textContent).toContain('Delete artifact');
    expect(d!.textContent).toContain('“app-release.apk” will be permanently deleted. This cannot be undone.');
    expect(Array.from(d!.querySelectorAll('button')).map((b) => b.textContent?.trim())).toEqual(expect.arrayContaining(['Cancel', 'Delete']));
    expect(nativeConfirm).not.toHaveBeenCalled();
    expect(m.apiFetch).not.toHaveBeenCalled();
  });

  it('Cancel closes the dialog and deletes nothing', async () => {
    render(compact);
    act(() => { deleteButton().click(); });
    await act(async () => { dialogButton('Cancel').click(); });
    expect(dialog()).toBeNull();
    expect(m.apiFetch).not.toHaveBeenCalled();
    expect(m.toast.success).not.toHaveBeenCalled();
  });

  it('Delete in the dialog deletes the artifact', async () => {
    render(compact);
    act(() => { deleteButton().click(); });
    await act(async () => { dialogButton('Delete').click(); });
    expect(m.apiFetch).toHaveBeenCalledTimes(1);
    expect(m.apiFetch).toHaveBeenCalledWith('/repos/alice/demo/assets/a1', { method: 'DELETE' });
    expect(m.toast.success).toHaveBeenCalledWith('Artifact deleted');
    expect(m.invalidate).toHaveBeenCalled();
    expect(dialog()).toBeNull();
    expect(nativeConfirm).not.toHaveBeenCalled();
  });
});
