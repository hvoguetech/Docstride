// @vitest-environment jsdom
// Edit and delete your own comments: the ⋯ menu only on your comments, delete asks first, the edit box.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement, type ReactNode } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

vi.mock('@/lib/use-api', () => ({ apiFetch: vi.fn(async () => ({ items: [] })), API_URL: 'http://api.test', getToken: () => 'tok' }));
// Radix menus need real pointer events to open; render the items inline so the test can click them.
vi.mock('@/components/ui/dropdown-menu', () => ({
  DropdownMenu: ({ children }: { children: ReactNode }) => createElement('div', null, children),
  DropdownMenuTrigger: ({ children }: { children: ReactNode }) => children,
  DropdownMenuContent: ({ children }: { children: ReactNode }) => createElement('div', { role: 'menu' }, children),
  DropdownMenuItem: ({ children, onSelect }: { children: ReactNode; onSelect?: () => void }) =>
    createElement('button', { role: 'menuitem', onClick: onSelect }, children),
}));
import { CommentEditBox, CommentOwnerContext, OwnCommentMenu, type CommentOwner } from './comment-own-actions';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root; let host: HTMLDivElement;
const edit = vi.fn(async (_id: string, _body: string) => {});
const remove = vi.fn(async (_id: string) => {});
const owner = (over: Partial<CommentOwner> = {}): CommentOwner => ({ meName: 'alice', edit, remove, ...over });
beforeEach(() => {
  edit.mockReset(); edit.mockResolvedValue(undefined); remove.mockReset(); remove.mockResolvedValue(undefined);
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; });

const render = (node: ReactNode, o: CommentOwner | null = owner()) =>
  act(() => { root.render(createElement(CommentOwnerContext.Provider, { value: o }, node)); });
const menu = (author: string | undefined, onEdit = vi.fn()) =>
  createElement(OwnCommentMenu, { id: 'c1', author, onEdit });
const byText = (t: string) => Array.from(host.querySelectorAll('button')).find((b) => b.textContent?.trim() === t) as HTMLButtonElement;
const ta = () => host.querySelector('textarea') as HTMLTextAreaElement;
const type = (text: string) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(ta(), text);
  ta().dispatchEvent(new Event('input', { bubbles: true }));
});
const key = (k: string, mods: KeyboardEventInit = {}) => act(() => {
  ta().dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true, ...mods }));
});
const box = () => createElement(CommentEditBox, { id: 'c1', slug: 'ws', initial: 'old text', onDone });
const onDone = vi.fn();

describe('OwnCommentMenu', () => {
  it('shows on your own comment', () => {
    render(menu('alice'));
    expect(host.querySelector('button[aria-label="Comment actions"]')).toBeTruthy();
  });

  it("shows nothing on someone else's comment, with no signed-in name, or with no provider", () => {
    render(menu('bob')); expect(host.innerHTML).toBe('');
    render(menu('alice'), owner({ meName: null })); expect(host.innerHTML).toBe('');
    render(menu(undefined)); expect(host.innerHTML).toBe('');
    render(menu('alice'), null); expect(host.innerHTML).toBe('');
  });

  it('Edit calls onEdit', () => {
    const onEdit = vi.fn();
    render(menu('alice', onEdit));
    act(() => { byText('Edit').click(); });
    expect(onEdit).toHaveBeenCalledTimes(1);
    expect(remove).not.toHaveBeenCalled();
  });

  it('Delete asks first and removes nothing until you confirm', async () => {
    render(menu('alice'));
    act(() => { byText('Delete').click(); });
    expect(host.textContent).toContain('Delete this comment?');
    expect(remove).not.toHaveBeenCalled();
    await act(async () => { byText('Delete').click(); });
    expect(remove).toHaveBeenCalledWith('c1');
  });

  it('Cancel on the question deletes nothing and brings the menu back', () => {
    render(menu('alice'));
    act(() => { byText('Delete').click(); });
    act(() => { byText('Cancel').click(); });
    expect(remove).not.toHaveBeenCalled();
    expect(host.querySelector('button[aria-label="Comment actions"]')).toBeTruthy();
  });

  it('a failed delete returns to the menu so you can try again', async () => {
    remove.mockRejectedValueOnce(new Error('nope'));
    render(menu('alice'));
    act(() => { byText('Delete').click(); });
    await act(async () => { byText('Delete').click(); });
    expect(host.textContent).not.toContain('Delete this comment?');
    expect(host.querySelector('button[aria-label="Comment actions"]')).toBeTruthy();
  });
});

describe('CommentEditBox', () => {
  beforeEach(() => onDone.mockClear());

  it('starts with the current text and Save is off until it changes', () => {
    render(box());
    expect(ta().value).toBe('old text');
    expect(byText('Save').disabled).toBe(true);
    type('old text  '); expect(byText('Save').disabled).toBe(true);   // only whitespace changed
    type('   '); expect(byText('Save').disabled).toBe(true);          // emptied
    type('new text'); expect(byText('Save').disabled).toBe(false);
  });

  it('Save sends the trimmed text and closes', async () => {
    render(box());
    type('  new text  ');
    await act(async () => { byText('Save').click(); });
    expect(edit).toHaveBeenCalledWith('c1', 'new text');
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  it('⌘/Ctrl+Enter saves; Escape cancels without saving', async () => {
    render(box());
    type('keyboard edit');
    await act(async () => { key('Enter', { ctrlKey: true }); });
    expect(edit).toHaveBeenCalledWith('c1', 'keyboard edit');
    onDone.mockClear();
    key('Escape');
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(edit).toHaveBeenCalledTimes(1);
  });

  it('Escape does not reach a parent that also closes on Escape', () => {
    const parent = vi.fn();
    document.body.addEventListener('keydown', parent);
    render(box());
    key('Escape');
    document.body.removeEventListener('keydown', parent);
    expect(parent).not.toHaveBeenCalled();
  });

  it('stays open with your text when saving fails', async () => {
    edit.mockRejectedValueOnce(new Error('offline'));
    render(box());
    type('my edit');
    await act(async () => { byText('Save').click(); });
    expect(onDone).not.toHaveBeenCalled();
    expect(ta().value).toBe('my edit');
    expect(byText('Save').disabled).toBe(false);
  });

  it('Cancel closes without saving', () => {
    render(box());
    type('changed');
    act(() => { byText('Cancel').click(); });
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(edit).not.toHaveBeenCalled();
  });
});
