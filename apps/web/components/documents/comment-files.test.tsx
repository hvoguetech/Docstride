// @vitest-environment jsdom
// Files on a comment: the checks, the upload as a file is added, paste / drop, and how a posted comment shows them.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('@/lib/use-api', () => ({ API_URL: 'http://api.test', getToken: () => 'tok', apiFetch: vi.fn() }));
import {
  checkCommentFile, formatSize, useCommentFiles, useFileDrop, ComposerFileStrip, AttachButton, DropOverlay,
  CommentFiles, MAX_COMMENT_FILES, type CommentFilesState,
} from './comment-files';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root; let host: HTMLDivElement;
const fetchMock = vi.fn();
beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
  (URL as unknown as { createObjectURL: unknown }).createObjectURL = vi.fn(() => 'blob:preview');
  (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = vi.fn();
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; vi.unstubAllGlobals(); });

const file = (name: string, type = 'image/png', size = 8) => new File([new Uint8Array(size).fill(1)], name, { type });
const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const uploadOk = (name = 'a.png', extra: Record<string, unknown> = {}) => ({
  ok: true, status: 200,
  json: async () => ({ id: `id-${name}`, filename: name, is_image: name.endsWith('.png'), size: 8, ...extra }),
});

let files: CommentFilesState;
let dropState: ReturnType<typeof useFileDrop>;
function Harness({ path = '/workspaces/ws/documents/d1/attachments' }: { path?: string }) {
  files = useCommentFiles(path);
  dropState = useFileDrop(files);
  return createElement('div', { 'data-testid': 'box', ...dropState.handlers },
    createElement(ComposerFileStrip, { files }), createElement(AttachButton, { files }),
    dropState.dragging ? createElement(DropOverlay) : null);
}
const mount = (path?: string) => act(() => { root.render(createElement(Harness, { path })); });
const box = () => host.querySelector('[data-testid="box"]') as HTMLElement;

describe('checkCommentFile / formatSize', () => {
  it('refuses scripts and programs, empty files and anything over 25 MB; takes the rest', () => {
    expect(checkCommentFile({ name: 'setup.exe', size: 10 })).toMatch(/\.exe files aren’t allowed/);
    expect(checkCommentFile({ name: 'run.SH', size: 10 })).toMatch(/\.sh files/);
    expect(checkCommentFile({ name: 'empty.txt', size: 0 })).toMatch(/is empty/);
    expect(checkCommentFile({ name: 'big.zip', size: 26 * 1024 * 1024 })).toMatch(/big\.zip is 26\.0 MB, over the 25 MB limit/);
    expect(checkCommentFile({ name: 'shot.png', size: 1000 })).toBeNull();
    expect(checkCommentFile({ name: 'notes', size: 1000 })).toBeNull();
    expect(checkCommentFile({ name: 'exactly.bin', size: 25 * 1024 * 1024 })).toBeNull();
  });
  it('writes sizes the way people read them', () => {
    expect([formatSize(0), formatSize(500), formatSize(2048), formatSize(1572864)]).toEqual(['', '500 B', '2 KB', '1.5 MB']);
  });
});

describe('useCommentFiles', () => {
  it('uploads a file as soon as it is added — to the document, signed in, as multipart — and keeps its id', async () => {
    fetchMock.mockResolvedValue(uploadOk('shot.png'));
    mount();
    act(() => files.addFiles([file('shot.png')]));
    expect(host.textContent).toContain('Uploading shot.png…');          // shown while it goes up
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('http://api.test/api/v1/workspaces/ws/documents/d1/attachments');
    expect(init.method).toBe('POST');
    expect(init.headers).toEqual({ Authorization: 'Bearer tok' });      // no Content-Type: the browser sets the boundary
    expect((init.body as FormData).get('file')).toBeInstanceOf(File);
    expect(files.ids).toEqual(['id-shot.png']);
    expect(files.uploading).toBe(false);
    expect(host.textContent).toContain('shot.png');
    expect(host.querySelector('[aria-busy]')).toBeNull();
    expect(host.querySelector('li img')).toBeTruthy();                  // a picture gets a thumbnail
  });

  it('keeps going when one file in a group fails, and says which', async () => {
    fetchMock
      .mockResolvedValueOnce(uploadOk('a.png'))
      .mockResolvedValueOnce({ ok: false, status: 413, json: async () => ({ detail: 'File exceeds 25 MB limit' }) });
    mount();
    act(() => files.addFiles([file('a.png'), file('b.png')]));
    await flush();
    expect(files.ids).toEqual(['id-a.png']);
    const alert = host.querySelector('[role="alert"]')!;
    expect(alert.textContent).toContain('b.png: File exceeds 25 MB limit');
  });

  it('reports a network failure and does not count the file', async () => {
    fetchMock.mockRejectedValue(new Error('Failed to fetch'));
    mount();
    act(() => files.addFiles([file('a.png')]));
    await flush();
    expect(files.ids).toEqual([]);
    expect(host.querySelector('[role="alert"]')!.textContent).toContain('a.png: Failed to fetch');
  });

  it('refuses a wrong file before uploading anything', async () => {
    mount();
    act(() => files.addFiles([file('setup.exe', 'application/octet-stream'), file('big.zip', 'application/zip', 26 * 1024 * 1024)]));
    await flush();
    expect(fetchMock).not.toHaveBeenCalled();
    const text = host.querySelector('[role="alert"]')!.textContent!;
    expect(text).toContain('setup.exe can’t be attached');
    expect(text).toContain('big.zip is 26.0 MB');
  });

  it('takes at most ten files, counting ones still uploading', async () => {
    fetchMock.mockImplementation(async () => uploadOk(`f${fetchMock.mock.calls.length}.png`));
    mount();
    act(() => files.addFiles(Array.from({ length: MAX_COMMENT_FILES + 2 }, (_, i) => file(`f${i}.png`))));
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(MAX_COMMENT_FILES);
    expect(host.querySelector('[role="alert"]')!.textContent).toMatch(/up to 10 files/);
    act(() => files.addFiles([file('one-more.png')]));
    await flush();
    expect(fetchMock).toHaveBeenCalledTimes(MAX_COMMENT_FILES);          // still full
  });

  it('lets a file be removed, which frees its place', async () => {
    fetchMock.mockResolvedValue(uploadOk('a.png'));
    mount();
    act(() => files.addFiles([file('a.png')]));
    await flush();
    act(() => (host.querySelector('button[aria-label="Remove a.png"]') as HTMLButtonElement).click());
    expect(files.ids).toEqual([]);
    expect(host.querySelector('ul[aria-label="Attached files"]')).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:preview');
  });

  it('clear() forgets everything', async () => {
    fetchMock.mockResolvedValue(uploadOk('a.png'));
    mount();
    act(() => files.addFiles([file('a.png')]));
    await flush();
    act(() => files.clear());
    expect(files.ids).toEqual([]);
    expect(host.textContent).toBe('');
  });

  it('does nothing without an upload path (the box takes no files)', () => {
    mount('');
    act(() => files.addFiles([file('a.png')]));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(files.enabled).toBe(false);
    expect(host.querySelector('button[aria-label="Attach files"]')).toBeNull();
  });

  it('the 📎 button opens the file picker, and picking files uploads them', async () => {
    fetchMock.mockResolvedValue(uploadOk('picked.png'));
    mount();
    const input = host.querySelector('input[type="file"]') as HTMLInputElement;
    const click = vi.spyOn(input, 'click');
    act(() => (host.querySelector('button[aria-label="Attach files"]') as HTMLButtonElement).click());
    expect(click).toHaveBeenCalled();
    Object.defineProperty(input, 'files', { value: [file('picked.png')], configurable: true });
    act(() => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    await flush();
    expect(files.ids).toEqual(['id-picked.png']);
  });
});

describe('useFileDrop', () => {
  const dragEvent = (type: string, over: Record<string, unknown>) => {
    const e = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(e, 'dataTransfer', { value: { dropEffect: '', ...over } });
    return e;
  };
  const pasteEvent = (clip: Record<string, unknown>) => {
    const e = new Event('paste', { bubbles: true, cancelable: true });
    Object.defineProperty(e, 'clipboardData', { value: clip });
    return e;
  };

  it('shows the drop overlay while a file is dragged over, and uploads what is dropped', async () => {
    fetchMock.mockResolvedValue(uploadOk('dropped.png'));
    mount();
    act(() => { box().dispatchEvent(dragEvent('dragenter', { types: ['Files'], files: [] })); });
    expect(host.textContent).toContain('Drop to attach');
    const drop = dragEvent('drop', { types: ['Files'], files: [file('dropped.png')] });
    act(() => { box().dispatchEvent(drop); });
    expect(drop.defaultPrevented).toBe(true);
    expect(host.textContent).not.toContain('Drop to attach');
    await flush();
    expect(files.ids).toEqual(['id-dropped.png']);
  });

  it('keeps the overlay while moving over children, and hides it when the drag leaves', () => {
    mount();
    const enter = () => act(() => { box().dispatchEvent(dragEvent('dragenter', { types: ['Files'] })); });
    const leave = () => act(() => { box().dispatchEvent(dragEvent('dragleave', { types: ['Files'] })); });
    enter(); enter();                       // box, then a child
    leave();                                // left the child
    expect(host.textContent).toContain('Drop to attach');
    leave();                                // left the box
    expect(host.textContent).not.toContain('Drop to attach');
  });

  it('ignores a drag that is not files (selected text, a link)', () => {
    mount();
    const enter = dragEvent('dragenter', { types: ['text/plain'] });
    act(() => { box().dispatchEvent(enter); });
    expect(enter.defaultPrevented).toBe(false);
    expect(host.textContent).not.toContain('Drop to attach');
  });

  it('turns a pasted screenshot into a file, but leaves pasted text alone', async () => {
    fetchMock.mockResolvedValue(uploadOk('image.png'));
    mount();
    const shot = pasteEvent({ files: [file('image.png')], getData: () => '' });
    act(() => { box().dispatchEvent(shot); });
    expect(shot.defaultPrevented).toBe(true);
    await flush();
    expect(files.ids).toEqual(['id-image.png']);

    const cells = pasteEvent({ files: [file('image.png')], getData: () => 'a\tb' });   // spreadsheet cells: text + picture
    act(() => { box().dispatchEvent(cells); });
    expect(cells.defaultPrevented).toBe(false);
    const plain = pasteEvent({ files: [], getData: () => 'just words' });
    act(() => { box().dispatchEvent(plain); });
    expect(plain.defaultPrevented).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('does nothing when the box takes no files', () => {
    mount('');
    const enter = dragEvent('dragenter', { types: ['Files'] });
    act(() => { box().dispatchEvent(enter); });
    expect(enter.defaultPrevented).toBe(false);
  });
});

describe('CommentFiles (a posted comment)', () => {
  const img = { id: 'p1', filename: 'diagram.png', is_image: true, url: '/api/v1/workspaces/ws/documents/d1/attachments/p1/download', size: 2048 };
  const pdf = { id: 'p2', filename: 'notes.pdf', is_image: false, url: '/api/v1/workspaces/ws/documents/d1/attachments/p2/download', size: 1572864 };
  const render = (attachments: unknown) => act(() => { root.render(createElement(CommentFiles, { attachments: attachments as never })); });

  it('shows nothing for a comment without files', () => {
    render(undefined); expect(host.innerHTML).toBe('');
    render([]); expect(host.innerHTML).toBe('');
  });

  it('shows a picture inline (fetched with the sign-in) and other files as a link with their size', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, blob: async () => new Blob(['x']) });
    render([img, pdf]);
    await flush();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe(`http://api.test${img.url}`);
    expect(init.headers).toEqual({ Authorization: 'Bearer tok' });
    expect(host.querySelector('img')!.getAttribute('src')).toBe('blob:preview');
    expect(host.querySelector('img')!.getAttribute('alt')).toBe('diagram.png');
    expect(host.textContent).toContain('notes.pdf');
    expect(host.textContent).toContain('1.5 MB');
    expect(fetchMock).toHaveBeenCalledTimes(1);                          // the pdf is not fetched until clicked
  });

  it('uses a link the store has already signed as it is, with no sign-in sent', async () => {
    render([{ ...img, url: 'https://bucket.s3.amazonaws.com/x.png?X-Amz-Signature=abc' }]);
    await flush();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(host.querySelector('img')!.getAttribute('src')).toContain('X-Amz-Signature=abc');
  });

  it('falls back to a plain file link when the picture cannot be loaded', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 404, blob: async () => new Blob() });
    render([img]);
    await flush();
    expect(host.querySelector('img')).toBeNull();
    expect(host.textContent).toContain('diagram.png');
  });

  it('downloads a file with the sign-in when its link is clicked', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, blob: async () => new Blob(['pdf']) });
    const anchorClick = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    render([pdf]);
    act(() => (host.querySelector('button[title="Download notes.pdf"]') as HTMLButtonElement).click());
    await flush();
    expect(fetchMock.mock.calls[0][0]).toBe(`http://api.test${pdf.url}`);
    expect(anchorClick).toHaveBeenCalled();
    anchorClick.mockRestore();
  });

  it('leaves out links and pinned documents (they are not files)', () => {
    render([{ id: 'l', filename: 'x', is_image: false, url: 'https://example.com', kind: 'link' }]);
    expect(host.innerHTML).toBe('');
  });
});
