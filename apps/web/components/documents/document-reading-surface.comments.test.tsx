// @vitest-environment jsdom
// Commenting on any line of a document: the gutter button, the comment box under the line, and the
// comment that gets posted.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createElement } from 'react';
import { act } from 'react-dom/test-utils';
import { createRoot, type Root } from 'react-dom/client';

const m = vi.hoisted(() => ({
  comments: [] as unknown[],
  apiFetch: vi.fn(async (_url: string, _init?: unknown): Promise<unknown> => ({})),
  refetch: vi.fn(),
  toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn() }),
}));
vi.mock('sonner', () => ({ toast: m.toast }));
vi.mock('@/lib/use-api', () => ({
  apiFetch: m.apiFetch, API_URL: 'http://api.test', getToken: () => 'tok',
  useApi: (url: string) => ({ data: url.includes('/suggestions') ? [] : m.comments, refetch: m.refetch }),
}));
vi.mock('./use-mermaid-hydration', () => ({ useMermaidHydration: () => {} }));
vi.mock('./use-visual-block-hydration', () => ({ useVisualBlockHydration: () => {} }));
import { DocumentReadingSurface } from './document-reading-surface';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const MD = '# Welcome\n\nThis workspace is where your team writes specs.\n\n- **Comments & approvals** — highlight any text to leave a comment\n- Plain item with no markup at all\n';
const COMMENTS_URL = '/workspaces/ws/documents/d1/comments';

let root: Root; let host: HTMLDivElement;
beforeEach(() => {
  m.comments = []; m.apiFetch.mockReset(); m.apiFetch.mockResolvedValue({}); m.refetch.mockClear();
  m.toast.success.mockClear(); m.toast.error.mockClear();
  host = document.createElement('div'); document.body.appendChild(host); root = createRoot(host);
});
afterEach(() => { act(() => root.unmount()); host.remove(); document.body.innerHTML = ''; });

const render = (over: Record<string, unknown> = {}) => act(() => {
  root.render(createElement(DocumentReadingSurface, {
    slug: 'ws', docId: 'd1', md: MD, canComment: true, canEdit: true, readOnly: false, onDocChanged: () => {}, revisionNumber: 3, ...over,
  }));
});
const hoverOver = (el: Element) => act(() => { el.dispatchEvent(new MouseEvent('mousemove', { bubbles: true })); });
const gutterButton = () => host.querySelector('button[aria-label="Comment on this line"]') as HTMLButtonElement | null;
const boxHost = () => host.querySelector('.doc-line-composer') as HTMLElement | null;
const byText = (root: ParentNode, text: string) => Array.from(root.querySelectorAll('button')).find((b) => b.textContent?.trim() === text) as HTMLButtonElement;
const type = (ta: HTMLTextAreaElement, text: string) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(ta, text);
  ta.dispatchEvent(new Event('input', { bubbles: true }));
});
const itemWithBold = () => Array.from(host.querySelectorAll('li')).find((li) => li.querySelector('strong'))!;

describe('commenting on a line', () => {
  it('hovering a line shows a comment button; leaving hides it', () => {
    render();
    expect(gutterButton()).toBeNull();
    hoverOver(host.querySelector('p')!);
    expect(gutterButton()).not.toBeNull();
    act(() => { host.querySelector('[class*="-ml-10"]')!.dispatchEvent(new MouseEvent('mouseout', { bubbles: true, relatedTarget: document.body })); });
    expect(gutterButton()).toBeNull();
  });

  it('no button when the viewer cannot comment or the version is locked', () => {
    render({ canComment: false });
    hoverOver(host.querySelector('p')!);
    expect(gutterButton()).toBeNull();
    render({ canComment: true, readOnly: true });
    hoverOver(host.querySelector('p')!);
    expect(gutterButton()).toBeNull();
  });

  it('clicking it opens the comment box right under that line, quoting the line', () => {
    render();
    const li = itemWithBold();
    hoverOver(li.querySelector('strong')!);
    act(() => { gutterButton()!.click(); });
    const box = boxHost()!;
    expect(box).not.toBeNull();
    expect(box.previousElementSibling).toBe(li);                // directly under the line
    expect(box.tagName).toBe('LI');                             // …and inside the list, not breaking it
    expect(box.querySelector('textarea')).not.toBeNull();
    expect(box.textContent).toContain('“Comments & approvals — highlight any text to leave a comment”');
    expect(gutterButton()).toBeNull();                          // one box at a time
  });

  it('posts the comment anchored to the line, on the version being read, then closes the box', async () => {
    render();
    hoverOver(host.querySelector('p')!);
    act(() => { gutterButton()!.click(); });
    const box = boxHost()!;
    type(box.querySelector('textarea')!, 'Which team?');
    await act(async () => { byText(box, 'Comment').click(); });
    expect(m.apiFetch).toHaveBeenCalledTimes(1);
    const [url, init] = m.apiFetch.mock.calls[0] as [string, { method: string; body: string }];
    expect(url).toBe(COMMENTS_URL);
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({
      body: 'Which team?', anchor_text: 'This workspace is where your team writes specs.', attachment_ids: [], revision_number: 3,
      pending: false,   // "Comment" posts it right away; "Add to review" would send pending: true
    });
    expect(boxHost()).toBeNull();
    expect(m.refetch).toHaveBeenCalled();
    expect(m.toast.success).toHaveBeenCalled();
  });

  it('files added in the box go up to the document and are sent with the comment', async () => {
    const upload = vi.fn(async (_u: string, _i: unknown) => ({
      ok: true, status: 200, json: async () => ({ id: 'att-1', filename: 'shot.png', is_image: true, size: 8 }),
    }));
    vi.stubGlobal('fetch', upload);
    (URL as unknown as { createObjectURL: unknown }).createObjectURL = vi.fn(() => 'blob:preview');
    (URL as unknown as { revokeObjectURL: unknown }).revokeObjectURL = vi.fn();
    try {
      render();
      hoverOver(host.querySelector('p')!);
      act(() => { gutterButton()!.click(); });
      const box = boxHost()!;
      expect(box.textContent).toContain('Paste, drop, or click to add files');
      const input = box.querySelector('input[type="file"]') as HTMLInputElement;
      Object.defineProperty(input, 'files', { value: [new File([new Uint8Array(8).fill(1)], 'shot.png', { type: 'image/png' })], configurable: true });
      await act(async () => { input.dispatchEvent(new Event('change', { bubbles: true })); await new Promise((r) => setTimeout(r, 0)); });
      expect(upload.mock.calls[0][0]).toBe('http://api.test/api/v1/workspaces/ws/documents/d1/attachments');
      type(box.querySelector('textarea')!, 'See this');
      await act(async () => { byText(box, 'Comment').click(); });
      const [, init] = m.apiFetch.mock.calls[0] as [string, { body: string }];
      expect(JSON.parse(init.body)).toMatchObject({ body: 'See this', attachment_ids: ['att-1'] });
    } finally { vi.unstubAllGlobals(); }
  });

  it('keeps the box and the draft when posting fails', async () => {
    m.apiFetch.mockRejectedValueOnce(new Error('Network down'));
    render();
    hoverOver(host.querySelector('p')!);
    act(() => { gutterButton()!.click(); });
    const box = boxHost()!;
    type(box.querySelector('textarea')!, 'Do not lose me');
    await act(async () => { byText(box, 'Comment').click(); });
    expect(m.toast.error).toHaveBeenCalledWith('Network down');
    expect(boxHost()).toBe(box);
    expect(box.querySelector('textarea')!.value).toBe('Do not lose me');
  });

  it('Cancel removes the box from the document', () => {
    render();
    hoverOver(host.querySelector('p')!);
    act(() => { gutterButton()!.click(); });
    expect(boxHost()).not.toBeNull();
    act(() => { byText(boxHost()!, 'Cancel').click(); });
    expect(boxHost()).toBeNull();
    expect(m.apiFetch).not.toHaveBeenCalled();
  });

  it('selecting text and choosing Add comment opens the same box under the line that holds it', () => {
    Range.prototype.getBoundingClientRect = () => ({ top: 100, left: 50, width: 80, height: 20, bottom: 120, right: 130, x: 50, y: 100, toJSON: () => ({}) });
    render();
    const p = host.querySelector('p')!;
    const text = p.firstChild!;
    const range = document.createRange(); range.setStart(text, 5); range.setEnd(text, 14);   // "workspace"
    const sel = window.getSelection()!; sel.removeAllRanges(); sel.addRange(range);
    act(() => { p.dispatchEvent(new MouseEvent('mouseup', { bubbles: true })); });
    act(() => { byText(document.body, 'Add comment').click(); });
    const box = boxHost()!;
    expect(box.previousElementSibling).toBe(p);
    expect(box.textContent).toContain('“workspace”');
  });
});

describe('comments already on the page', () => {
  it('highlights an anchor even when bold splits the text', () => {
    m.comments = [{ id: 'c1', parent_comment_id: null, body: 'hi', anchor_text: 'Comments & approvals — highlight any text to leave a comment' }];
    render();
    const marks = host.querySelectorAll('mark.doc-cmt[data-thread="c1"]');
    expect(marks.length).toBe(2);   // one inside the <strong>, one for the rest
    expect(Array.from(marks).map((x) => x.textContent).join('')).toBe('Comments & approvals — highlight any text to leave a comment');
    expect(itemWithBold().textContent).toBe('Comments & approvals — highlight any text to leave a comment');   // text unchanged
  });
});

describe('opening a comment thread from a highlight', () => {
  const thread = () => [{
    id: 't1', parent_comment_id: null, body: 'Top comment', author_username: 'alice', resolved: false,
    anchor_text: 'This workspace is where your team writes specs.', created_at: new Date().toISOString(),
  }];
  const mark = () => host.querySelector('mark[data-thread="t1"]') as HTMLElement;
  const threadHost = () => host.querySelector('.doc-line-thread') as HTMLElement | null;

  it('opens in the flow right after the line, so the text below moves down instead of being covered', () => {
    m.comments = thread();
    render();
    const para = mark().closest('p')!;
    act(() => { mark().click(); });
    expect(threadHost()).not.toBeNull();
    expect(para.nextElementSibling).toBe(threadHost());
    expect(threadHost()!.textContent).toContain('Top comment');
    expect(host.querySelector('.fixed')).toBeNull();          // no floating overlay
  });

  it('Reply… opens the full comment box and posts a reply to the thread', async () => {
    m.comments = thread();
    render();
    act(() => { mark().click(); });
    act(() => { byText(threadHost()!, 'Reply…').click(); });
    const ta = threadHost()!.querySelector('textarea') as HTMLTextAreaElement;
    expect(ta).not.toBeNull();
    type(ta, 'Agreed');
    await act(async () => { byText(threadHost()!, 'Reply').click(); });
    const [url, init] = m.apiFetch.mock.calls.at(-1)!;
    expect(url).toBe(COMMENTS_URL);
    expect(JSON.parse((init as { body: string }).body)).toMatchObject({ body: 'Agreed', parent_comment_id: 't1' });
    expect(threadHost()!.querySelector('textarea')).toBeNull();   // the box folds back after posting
  });

  it('a failed reply keeps the box and the draft', async () => {
    m.comments = thread();
    render();
    act(() => { mark().click(); });
    act(() => { byText(threadHost()!, 'Reply…').click(); });
    type(threadHost()!.querySelector('textarea') as HTMLTextAreaElement, 'Draft text');
    m.apiFetch.mockRejectedValueOnce(new Error('offline'));
    await act(async () => { byText(threadHost()!, 'Reply').click(); });
    expect((threadHost()!.querySelector('textarea') as HTMLTextAreaElement).value).toBe('Draft text');
  });

  it('✕ closes it and takes its place in the document away', () => {
    m.comments = thread();
    render();
    act(() => { mark().click(); });
    act(() => { (threadHost()!.querySelector('button[aria-label="Close thread"]') as HTMLButtonElement).click(); });
    expect(threadHost()).toBeNull();
  });
});

describe('batch review', () => {
  const openBox = () => {
    hoverOver(host.querySelector('p')!);
    act(() => { gutterButton()!.click(); });
    return boxHost()!;
  };
  const reviewBar = () => host.querySelector('[aria-label="Your review"]') as HTMLElement | null;

  it('"Add to review" saves the comment as a pending draft instead of posting it', async () => {
    render();
    const box = openBox();
    type(box.querySelector('textarea')!, 'tighten this');
    await act(async () => { byText(box, 'Add to review').click(); });
    const [url, init] = m.apiFetch.mock.calls[0] as [string, { method: string; body: string }];
    expect(url).toBe(COMMENTS_URL);
    expect(JSON.parse(init.body)).toMatchObject({ body: 'tighten this', pending: true, revision_number: 3 });
    expect(m.toast.success).not.toHaveBeenCalled();   // nothing was published
  });

  it('with drafts: the review bar shows the count, "Add to review" becomes the primary action', () => {
    m.comments = [{ id: 'c1', parent_comment_id: null, body: 'x', anchor_text: 'This workspace', pending: true }];
    render();
    expect(reviewBar()!.textContent).toContain('1 pending comment');
    expect(host.querySelector('mark.doc-cmt--pending')).not.toBeNull();
    const box = openBox();
    expect(byText(box, 'Comment now')).toBeTruthy();
    const buttons = Array.from(box.querySelectorAll('button')).map((b) => b.textContent?.trim());
    expect(buttons[buttons.length - 1]).toBe('Add to review');   // the primary (last) button
  });

  it('"Submit review" sends the drafts with the summary', async () => {
    m.comments = [{ id: 'c1', parent_comment_id: null, body: 'x', anchor_text: 'This workspace', pending: true }];
    m.apiFetch.mockResolvedValue({ count: 2 });
    const onCommentsChanged = vi.fn();
    render({ onCommentsChanged });
    act(() => { byText(reviewBar()!, 'Finish review').click(); });
    type(reviewBar()!.querySelector('textarea')!, 'Overall: close');
    await act(async () => { byText(reviewBar()!, 'Submit review').click(); });
    const [url, init] = m.apiFetch.mock.calls[0] as [string, { method: string; body: string }];
    expect(url).toBe(`${COMMENTS_URL}/submit-review`);
    expect(JSON.parse(init.body)).toEqual({ summary: 'Overall: close', revision_number: 3 });
    expect(onCommentsChanged).toHaveBeenCalled();
    expect(m.toast.success).toHaveBeenCalledWith('Review submitted · 2 comments');
  });

  it('no review bar without drafts', () => {
    m.comments = [{ id: 'c1', parent_comment_id: null, body: 'x', anchor_text: 'This workspace' }];
    render();
    expect(reviewBar()).toBeNull();
  });
});

describe('commenting on visual blocks (mockups, diagrams, tables)', () => {
  const MOCKUP = '<title>Checkout</title><button>Pay now</button>';
  const VMD = `# Spec\n\nIntro line.\n\n\`\`\`mockup\n${MOCKUP}\n\`\`\`\n\n| Reason | Share |\n| --- | --- |\n| Timeout | 74% |\n`;
  const bar = (kind: string) => host.querySelector(`[data-visual-bar="${kind}"]`) as HTMLElement | null;

  it('each visual block gets a Comment control; a comment on it is anchored to the block', async () => {
    render({ md: VMD });
    expect(bar('mockup')).not.toBeNull();
    expect(bar('table')).not.toBeNull();
    act(() => { byText(bar('mockup')!, 'Comment').click(); });
    const box = boxHost()!;
    expect(box).not.toBeNull();
    expect(box.previousElementSibling?.matches('.doc-visual')).toBe(true);     // right under the mockup
    expect(box.textContent).toContain('Mockup: Checkout');                     // readable, no hash
    type(box.querySelector('textarea')!, 'Make the CTA bigger');
    await act(async () => { byText(box, 'Comment').click(); });
    const [, init] = m.apiFetch.mock.calls[0] as [string, { body: string }];
    expect(JSON.parse(init.body).anchor_text).toMatch(/^\[Mockup: Checkout\] #[0-9a-f]{8}$/);
  });

  it('tables are labelled by their header row', async () => {
    render({ md: VMD });
    act(() => { byText(bar('table')!, 'Comment').click(); });
    type(boxHost()!.querySelector('textarea')!, 'Add the p90 column');
    await act(async () => { byText(boxHost()!, 'Comment').click(); });
    const [, init] = m.apiFetch.mock.calls[0] as [string, { body: string }];
    expect(JSON.parse(init.body).anchor_text).toMatch(/^\[Table: Reason \| Share\] #[0-9a-f]{8}$/);
  });

  it('existing comments on a block show as numbered chips that open the thread under it', () => {
    render({ md: VMD });
    const anchor = (document.querySelector('[data-block-kind="mockup"]') as HTMLElement).dataset.blockHash!;
    m.comments = [
      { id: 'v1', parent_comment_id: null, body: 'Bigger CTA', anchor_text: `[Mockup: Checkout] #${anchor}` },
      { id: 'v2', parent_comment_id: null, body: 'Wrong colour', anchor_text: `[Mockup: Checkout] #${anchor} › button "Pay now" @body:nth-of-type(1) > button:nth-of-type(1)` },
    ];
    render({ md: VMD + '\n' });           // new md → re-render with the comments
    const chips = Array.from(bar('mockup')!.querySelectorAll('button[data-thread]'));
    expect(chips.map((c) => c.textContent)).toEqual(['1', '2']);
    act(() => { (chips[1] as HTMLButtonElement).click(); });
    const thread = host.querySelector('[data-inline-thread="v2"]')!;
    expect(thread).not.toBeNull();
    expect(thread.textContent).toContain('Mockup: Checkout › button "Pay now"');
    expect(thread.textContent).not.toContain('nth-of-type');
    // Visual anchors never turn into text highlights.
    expect(host.querySelector('mark[data-thread]')).toBeNull();
  });

  it('a comment on an earlier version of a block stays on it, marked as such', () => {
    render({ md: VMD });
    const current = (document.querySelector('[data-block-kind="mockup"]') as HTMLElement).dataset.blockHash!;
    const old = current === '00000000' ? '11111111' : '00000000';
    m.comments = [
      { id: 'o1', parent_comment_id: null, body: 'Bigger CTA', anchor_text: `[Mockup: Checkout] #${old}` },     // same label
      { id: 'o2', parent_comment_id: null, body: 'Order', anchor_text: `[Table: Old header] #${old}` },         // only table
      { id: 'o3', parent_comment_id: null, body: 'Gone', anchor_text: `[Diagram: flowchart] #${old}` },        // no diagram left
      { id: 'c1', parent_comment_id: null, body: 'Fine', anchor_text: `[Mockup: Checkout] #${current}` },
    ];
    render({ md: VMD + '\n' });
    const chips = Array.from(bar('mockup')!.querySelectorAll('button[data-thread]'));
    expect(chips.map((c) => [c.getAttribute('data-thread'), c.hasAttribute('data-changed')]))
      .toEqual([['o1', true], ['c1', false]]);
    expect(chips[0].getAttribute('title')).toContain('earlier version of this mockup');
    expect(bar('table')!.querySelector('button[data-thread="o2"]')?.hasAttribute('data-changed')).toBe(true);
    expect(host.querySelector('button[data-thread="o3"]')).toBeNull();

    act(() => { (chips[0] as HTMLButtonElement).click(); });
    expect(host.querySelector('[data-inline-thread="o1"] [data-earlier-version]')).not.toBeNull();
    act(() => { (chips[1] as HTMLButtonElement).click(); });
    expect(host.querySelector('[data-inline-thread="c1"] [data-earlier-version]')).toBeNull();
  });

  it('a point-and-comment inside the mockup anchors to the picked element', async () => {
    render({ md: VMD });
    const block = document.querySelector('[data-block-kind="mockup"]') as HTMLElement;
    const frame = document.createElement('iframe');          // what hydration mounts (mocked out here)
    frame.setAttribute('data-mockup-frame', '');
    block.appendChild(frame);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { source: 'docstride-mockup', type: 'picked', description: 'button "Pay now"', selector: 'body:nth-of-type(1) > button:nth-of-type(1)' },
        source: frame.contentWindow,
      }));
    });
    const box = boxHost()!;
    expect(box.textContent).toContain('Mockup: Checkout › button "Pay now"');
    type(box.querySelector('textarea')!, 'Use the brand colour');
    await act(async () => { byText(box, 'Comment').click(); });
    const [, init] = m.apiFetch.mock.calls[0] as [string, { body: string }];
    expect(JSON.parse(init.body).anchor_text).toBe(
      `[Mockup: Checkout] #${block.dataset.blockHash} › button "Pay now" @body:nth-of-type(1) > button:nth-of-type(1)`);
  });

  it('the full-size mockup view asks for Point with an event, and the frame is told to pick', () => {
    render({ md: VMD });
    const block = document.querySelector('[data-block-kind="mockup"]') as HTMLElement;
    const frame = document.createElement('iframe');
    frame.setAttribute('data-mockup-frame', '');
    const viewer = document.createElement('div');           // stands in for the hydrated viewer
    viewer.appendChild(frame);
    block.appendChild(viewer);
    expect(block.closest('[data-visual-commentable]')).not.toBeNull();
    const sent: unknown[] = [];
    frame.contentWindow!.postMessage = ((d: unknown) => { sent.push(d); }) as typeof window.postMessage;
    act(() => { viewer.dispatchEvent(new CustomEvent('docstride:mockup-point', { bubbles: true })); });
    expect(sent).toContainEqual({ target: 'docstride-mockup', type: 'pick' });
  });

  it('ignores picks from frames that are not this document\'s mockups', () => {
    render({ md: VMD });
    const stranger = document.createElement('iframe');
    document.body.appendChild(stranger);
    act(() => {
      window.dispatchEvent(new MessageEvent('message', {
        data: { source: 'docstride-mockup', type: 'picked', description: 'x', selector: 'y' }, source: stranger.contentWindow,
      }));
    });
    expect(boxHost()).toBeNull();
  });

  it('no Comment controls when the viewer cannot comment', () => {
    render({ md: VMD, canComment: false });
    expect(bar('mockup')).toBeNull();
    expect(document.querySelector('[data-visual-commentable]')).toBeNull();
  });
});
