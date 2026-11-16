// @vitest-environment jsdom
// The GitHub-style comment box: Write / Preview tabs, formatting toolbar, Cancel / Comment.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('@/lib/use-api', () => ({ apiFetch: vi.fn(async () => ({ items: [] })), API_URL: 'http://api.test', getToken: () => 'tok' }));
import { CommentComposer } from './comment-composer';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root; let host: HTMLDivElement;
const onSubmit = vi.fn(async (_b: string, _ids: string[]) => {});
const onCancel = vi.fn();
beforeEach(() => {
  onSubmit.mockClear(); onCancel.mockClear();
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; });

const render = (props: Partial<Parameters<typeof CommentComposer>[0]> = {}) =>
  act(() => { root.render(createElement(CommentComposer, { slug: 'ws', onSubmit, onCancel, ...props })); });
const ta = () => host.querySelector('textarea') as HTMLTextAreaElement;
const btn = (label: string) => host.querySelector(`button[aria-label="${label}"]`) as HTMLButtonElement;
const byText = (text: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.trim() === text) as HTMLButtonElement;
const type = (text: string) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(ta(), text);
  ta().dispatchEvent(new Event('input', { bubbles: true }));
});
const key = (k: string, mods: KeyboardEventInit = {}) => act(() => {
  ta().dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...mods }));
});

describe('CommentComposer', () => {
  it('opens on Write with the formatting toolbar, and Comment is disabled until something is typed', () => {
    render();
    expect(host.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toBe('Write');
    for (const label of ['Heading', 'Bold', 'Italic', 'Quote', 'Code', 'Link', 'Bulleted list', 'Numbered list', 'Mention someone']) {
      expect(btn(label), label).toBeTruthy();
    }
    expect(byText('Comment').disabled).toBe(true);
    type('   ');
    expect(byText('Comment').disabled).toBe(true);
    type('Looks good');
    expect(byText('Comment').disabled).toBe(false);
  });

  it('posts the trimmed text when Comment is clicked', async () => {
    render();
    type('  Looks good  ');
    await act(async () => { byText('Comment').click(); });
    expect(onSubmit).toHaveBeenCalledWith('Looks good', []);
  });

  it('⌘/Ctrl + Enter posts, Escape cancels', async () => {
    render();
    type('via keyboard');
    await act(async () => { key('Enter', { ctrlKey: true }); });
    expect(onSubmit).toHaveBeenCalledWith('via keyboard', []);
    await act(async () => { key('Enter', { metaKey: true }); });
    expect(onSubmit).toHaveBeenCalledTimes(2);
    key('Escape');
    expect(onCancel).toHaveBeenCalledTimes(1);
  });

  it('Cancel calls onCancel without posting', () => {
    render();
    type('draft');
    act(() => { byText('Cancel').click(); });
    expect(onCancel).toHaveBeenCalled();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('shows the commented text above the box', () => {
    render({ quote: 'highlight any text to leave a comment' });
    expect(host.textContent).toContain('“highlight any text to leave a comment”');
  });

  it('Preview renders the Markdown, hides the toolbar, and Write brings the text back', () => {
    render();
    type('a **bold** word');
    act(() => { byText('Preview').click(); });
    expect(host.querySelector('textarea')).toBeNull();
    expect(host.querySelector('[role="toolbar"]')).toBeNull();
    expect(host.querySelector('[role="tabpanel"] strong')?.textContent).toBe('bold');
    act(() => { byText('Write').click(); });
    expect(ta().value).toBe('a **bold** word');
  });

  it('Preview of an empty box says there is nothing to preview', () => {
    render();
    act(() => { byText('Preview').click(); });
    expect(host.textContent).toContain('Nothing to preview');
  });

  it('arrow keys move between the tabs', () => {
    render();
    const write = host.querySelector('[role="tab"][aria-selected="true"]') as HTMLButtonElement;
    act(() => { write.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })); });
    expect(host.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toBe('Preview');
  });

  it('a toolbar button formats the selected text and keeps it selected', () => {
    render();
    type('make this loud');
    act(() => { ta().focus(); ta().setSelectionRange(5, 9); });
    act(() => { btn('Bold').click(); });
    expect(ta().value).toBe('make **this** loud');
    expect(ta().value.slice(ta().selectionStart, ta().selectionEnd)).toBe('this');
  });

  it('Quote and bulleted list prefix the line', () => {
    render();
    type('first');
    act(() => { btn('Quote').click(); });
    expect(ta().value).toBe('> first');
    act(() => { btn('Bulleted list').click(); });
    expect(ta().value).toBe('- > first');
  });

  it('is not busy after posting, so it can post again', async () => {
    onSubmit.mockImplementationOnce(async () => {});
    render();
    type('keep me');
    await act(async () => { byText('Comment').click(); });
    expect(ta().value).toBe('keep me');
    expect(byText('Comment').disabled).toBe(false);   // no longer busy, can post again
  });
});

// ── files: 📎 button, paste / drop / pick, uploading, and the ids sent with the comment ──────────────
describe('CommentComposer — files', () => {
  const PATH = '/workspaces/ws/documents/d1/attachments';
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
    (URL as unknown as { createObjectURL: unknown }).createObjectURL = vi.fn(() => 'blob:preview');
    (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = vi.fn();
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  const file = (name: string, type = 'image/png') => new File([new Uint8Array(8).fill(1)], name, { type });
  const ok = (name: string) => ({ ok: true, status: 200, json: async () => ({ id: `id-${name}`, filename: name, is_image: /\.png$/.test(name), size: 8 }) });
  const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const root_ = () => host.querySelector('[role="group"]') as HTMLElement;
  const pick = async (...files: File[]) => {
    const input = host.querySelector('input[type="file"]') as HTMLInputElement;
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    act(() => { input.dispatchEvent(new Event('change', { bubbles: true })); });
    await flush();
  };
  const event = (type: string, prop: string, value: unknown) => {
    const e = new Event(type, { bubbles: true, cancelable: true });
    Object.defineProperty(e, prop, { value });
    return e;
  };

  it('offers the 📎 button and "Paste, drop, or click to add files" only when it can take files', () => {
    render();
    expect(btn('Attach files')).toBeNull();
    expect(host.textContent).not.toContain('Paste, drop, or click to add files');
    act(() => root.unmount()); host.innerHTML = ''; root = createRoot(host);
    render({ uploadPath: PATH });
    expect(btn('Attach files')).toBeTruthy();
    expect(host.textContent).toContain('Paste, drop, or click to add files');
    expect(host.querySelector('[role="toolbar"] button[aria-label="Attach files"]')).toBeTruthy();   // beside the formatting buttons
  });

  it('the hint line opens the file picker too', () => {
    render({ uploadPath: PATH });
    const input = host.querySelector('input[type="file"]') as HTMLInputElement;
    const click = vi.spyOn(input, 'click');
    act(() => byText('Paste, drop, or click to add files').click());
    expect(click).toHaveBeenCalled();
  });

  it('uploads a picked file, shows it, and sends its id with the comment', async () => {
    fetchMock.mockResolvedValue(ok('diagram.png'));
    render({ uploadPath: PATH });
    await pick(file('diagram.png'));
    expect(host.querySelector('ul[aria-label="Attached files"]')!.textContent).toContain('diagram.png');
    type('See the diagram');
    act(() => byText('Comment').click());
    expect(onSubmit).toHaveBeenCalledWith('See the diagram', ['id-diagram.png']);
  });

  it('sends several files, in the order they went up', async () => {
    fetchMock.mockImplementation(async (_u: string, init: { body: FormData }) => ok((init.body.get('file') as File).name));
    render({ uploadPath: PATH });
    await pick(file('a.png'), file('b.pdf', 'application/pdf'));
    type('two files');
    act(() => byText('Comment').click());
    expect(onSubmit).toHaveBeenCalledWith('two files', ['id-a.png', 'id-b.pdf']);
  });

  it('holds the Comment button while a file is still uploading', async () => {
    let finish: (v: unknown) => void = () => {};
    fetchMock.mockReturnValue(new Promise((r) => { finish = r; }));
    render({ uploadPath: PATH });
    type('waiting');
    await pick(file('slow.png'));
    expect(host.textContent).toContain('Uploading slow.png…');
    expect(host.textContent).toContain('Uploading files…');
    expect(byText('Comment').disabled).toBe(true);
    key('Enter', { metaKey: true });                       // the keyboard can't send it either
    expect(onSubmit).not.toHaveBeenCalled();
    await act(async () => { finish(ok('slow.png')); await new Promise((r) => setTimeout(r, 0)); });
    expect(byText('Comment').disabled).toBe(false);
    act(() => byText('Comment').click());
    expect(onSubmit).toHaveBeenCalledWith('waiting', ['id-slow.png']);
  });

  it('a file that fails to upload is reported and left out; the comment still sends', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 400, json: async () => ({ detail: 'File type .exe is not allowed' }) });
    render({ uploadPath: PATH });
    await pick(file('fine-looking.png'));
    expect(host.querySelector('[role="alert"]')!.textContent).toContain('fine-looking.png: File type .exe is not allowed');
    type('text only');
    act(() => byText('Comment').click());
    expect(onSubmit).toHaveBeenCalledWith('text only', []);
  });

  it('a removed file is not sent', async () => {
    fetchMock.mockResolvedValue(ok('oops.png'));
    render({ uploadPath: PATH });
    await pick(file('oops.png'));
    act(() => btn('Remove oops.png').click());
    type('no file');
    act(() => byText('Comment').click());
    expect(onSubmit).toHaveBeenCalledWith('no file', []);
  });

  it('drag a file onto the box: an overlay shows, and dropping uploads it', async () => {
    fetchMock.mockResolvedValue(ok('dropped.png'));
    render({ uploadPath: PATH });
    act(() => { root_().dispatchEvent(event('dragenter', 'dataTransfer', { types: ['Files'] })); });
    expect(host.textContent).toContain('Drop to attach');
    act(() => { root_().dispatchEvent(event('drop', 'dataTransfer', { types: ['Files'], files: [file('dropped.png')] })); });
    await flush();
    expect(host.textContent).not.toContain('Drop to attach');
    expect(host.querySelector('ul[aria-label="Attached files"]')!.textContent).toContain('dropped.png');
  });

  it('pasting a screenshot into the text box attaches it instead of pasting nothing', async () => {
    fetchMock.mockResolvedValue(ok('image.png'));
    render({ uploadPath: PATH });
    const paste = event('paste', 'clipboardData', { files: [file('image.png')], getData: () => '' });
    act(() => { ta().dispatchEvent(paste); });
    await flush();
    expect(paste.defaultPrevented).toBe(true);
    expect(host.querySelector('ul[aria-label="Attached files"]')!.textContent).toContain('image.png');
  });

  it('ordinary pasted text still pastes as text', () => {
    render({ uploadPath: PATH });
    const paste = event('paste', 'clipboardData', { files: [], getData: () => 'words' });
    act(() => { ta().dispatchEvent(paste); });
    expect(paste.defaultPrevented).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('the files stay listed on the Preview tab', async () => {
    fetchMock.mockResolvedValue(ok('diagram.png'));
    render({ uploadPath: PATH });
    await pick(file('diagram.png'));
    act(() => byText('Preview').click());
    expect(host.querySelector('ul[aria-label="Attached files"]')!.textContent).toContain('diagram.png');
    expect(host.textContent).not.toContain('Paste, drop, or click to add files');   // the hint is for writing
  });

  it('if the caller keeps the box open after a failed post, the text and the files are still there to retry', async () => {
    fetchMock.mockResolvedValue(ok('keep.png'));
    render({ uploadPath: PATH });
    await pick(file('keep.png'));
    type('draft stays');
    await act(async () => { byText('Comment').click(); });     // the caller toasts the error and does not close the box
    expect(onSubmit).toHaveBeenCalledWith('draft stays', ['id-keep.png']);
    expect(ta().value).toBe('draft stays');
    expect(host.querySelector('ul[aria-label="Attached files"]')!.textContent).toContain('keep.png');
  });
});
