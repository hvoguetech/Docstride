// @vitest-environment jsdom
// Fixes found by adding every block type to a document:
//  • saving an Edit window (diagram / data model / mockup / drawing) reaches the block even if its
//    view was rebuilt while the window was open;
//  • Enter in a to-do starts the next to-do (and Tab nests);
//  • empty table cells show no "press '/'" hint.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { Markdown } from 'tiptap-markdown';
import { TextSelection } from '@tiptap/pm/state';
import { Placeholder } from './extensions';
import { TABLE_EXTENSIONS, TASK_EXTENSIONS } from './table-extensions';
import { Mermaid } from './mermaid-extension';
import { visualBlockExtensions } from './visual-block-extension';
import { saveBlockSource, currentPos } from './node-source';

vi.mock('../mermaid-diagram', () => ({ MermaidDiagram: () => null, useIsDark: () => false }));
vi.mock('../visual-block-view', () => ({ VisualBlockView: () => null }));
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { error: vi.fn(), success: vi.fn() }) }));

const editors: Editor[] = [];
async function open(content: string, withElement = false) {
  const element = withElement ? document.body.appendChild(document.createElement('div')) : undefined;
  const editor = new Editor({
    element,
    extensions: [StarterKit, Markdown.configure({ html: false, linkify: true, breaks: false }), Placeholder,
      Mermaid, ...visualBlockExtensions(() => {}), ...TABLE_EXTENSIONS, ...TASK_EXTENSIONS],
    content,
  });
  editors.push(editor);
  await new Promise((r) => setTimeout(r, 0));
  return editor;
}
afterEach(() => { editors.splice(0).forEach((e) => e.destroy()); document.body.innerHTML = ''; });

const md = (e: Editor) => e.storage.markdown.getMarkdown() as string;
const positionsOf = (e: Editor, type: string) => {
  const out: number[] = [];
  e.state.doc.descendants((n, pos) => { if (n.type.name === type) out.push(pos); });
  return out;
};
/** Put the cursor at the end of the first text block containing `text`. */
function cursorAfter(e: Editor, text: string) {
  let at = -1;
  e.state.doc.descendants((n, pos) => { if (at < 0 && n.isTextblock && n.textContent === text) at = pos + n.nodeSize - 1; });
  if (at < 0) throw new Error(`no line "${text}"`);
  e.view.dispatch(e.state.tr.setSelection(TextSelection.create(e.state.doc, at)));
}

describe('saving an Edit window into its block', () => {
  const DOC = 'Intro\n\n```mermaid\nflowchart LR\n  A --> B\n```\n\n```mockup\n<h1>Hi</h1>\n```\n\nOutro';

  it('writes the new source into the block at the position it had', async () => {
    const e = await open(DOC);
    const [pos] = positionsOf(e, 'mermaid');
    expect(saveBlockSource(e, 'mermaid', 'flowchart LR\n  A --> B', pos, 'flowchart LR\n  A --> C')).toBe(true);
    expect(md(e)).toContain('A --> C');
    expect(md(e)).not.toContain('A --> B');
  });

  it('finds the block again when it has moved (text added above it while the window was open)', async () => {
    const e = await open(DOC);
    const [pos] = positionsOf(e, 'visual_mockup');
    e.commands.insertContentAt(0, '<p>New first line</p>');
    expect(saveBlockSource(e, 'visual_mockup', '<h1>Hi</h1>', pos, '<h1>Hi</h1>\n<p>Added</p>')).toBe(true);
    expect(md(e)).toContain('<p>Added</p>');
  });

  it('works with no position at all (the view could not say where it was)', async () => {
    const e = await open(DOC);
    expect(saveBlockSource(e, 'mermaid', 'flowchart LR\n  A --> B', null, 'flowchart TD\n  X --> Y')).toBe(true);
    expect(md(e)).toContain('X --> Y');
  });

  it('with two identical blocks, changes only the one that was opened', async () => {
    const e = await open('```mermaid\nflowchart LR\n  A --> B\n```\n\nmid\n\n```mermaid\nflowchart LR\n  A --> B\n```');
    const [, second] = positionsOf(e, 'mermaid');
    saveBlockSource(e, 'mermaid', 'flowchart LR\n  A --> B', second, 'flowchart LR\n  Z --> Z');
    const sources = positionsOf(e, 'mermaid').map((p) => e.state.doc.nodeAt(p)!.attrs.source);
    expect(sources).toEqual(['flowchart LR\n  A --> B', 'flowchart LR\n  Z --> Z']);
  });

  it('reports failure (and changes nothing) when the block is gone', async () => {
    const e = await open(DOC);
    const before = md(e);
    expect(saveBlockSource(e, 'mermaid', 'something that is not in the document', 0, 'x')).toBe(false);
    expect(md(e)).toBe(before);
  });

  it('currentPos copes with a missing or failing getPos', () => {
    expect(currentPos(() => 12)).toBe(12);
    expect(currentPos(undefined)).toBeNull();
    expect(currentPos(() => { throw new Error('gone'); })).toBeNull();
  });
});

describe('to-do list keys', () => {
  it('Enter at the end of a to-do starts a new, unticked to-do', async () => {
    const e = await open('- [x] one\n- [ ] two\n\nafter');
    cursorAfter(e, 'one');
    e.commands.keyboardShortcut('Enter');
    e.commands.insertContent('one and a half');
    // (task lists are written with a blank line between items; that was already so before this fix)
    expect(md(e)).toMatch(/- \[x\] one\n+- \[ \] one and a half\n+- \[ \] two/);
  });

  it('Enter on an empty to-do leaves the list', async () => {
    const e = await open('- [ ] one\n\nafter');
    cursorAfter(e, 'one');
    e.commands.keyboardShortcut('Enter');
    e.commands.keyboardShortcut('Enter');
    e.commands.insertContent('outside');
    expect(md(e)).toMatch(/- \[ \] one\n\noutside/);
  });

  it('Tab nests a to-do under the one above, Shift+Tab brings it back', async () => {
    const e = await open('- [ ] one\n- [ ] two');
    cursorAfter(e, 'two');
    e.commands.keyboardShortcut('Tab');
    expect(md(e)).toMatch(/- \[ \] one\n+ {2,}- \[ \] two/);
    e.commands.keyboardShortcut('Shift-Tab');
    expect(md(e)).toMatch(/^- \[ \] one\n+- \[ \] two/);
  });

  it('Enter in an ordinary bullet list still works as before', async () => {
    const e = await open('- a\n- b');
    cursorAfter(e, 'a');
    e.commands.keyboardShortcut('Enter');
    e.commands.insertContent('a2');
    expect(md(e)).toContain('- a\n- a2\n- b');
  });
});

describe('placeholder hint', () => {
  it('is not shown in empty table cells', async () => {
    const e = await open('| H1 | H2 |\n| --- | --- |\n|  |  |', true);
    // put the cursor in an empty body cell
    let cell = -1;
    e.state.doc.descendants((n, pos) => { if (cell < 0 && n.type.name === 'tableCell') cell = pos + 2; });
    e.view.dispatch(e.state.tr.setSelection(TextSelection.create(e.state.doc, cell)));
    expect(e.view.dom.querySelector('td .doc-empty, th .doc-empty')).toBeNull();
  });

  it('is still shown on an empty line outside a table', async () => {
    const e = await open('text', true);
    e.commands.insertContentAt(e.state.doc.content.size, { type: 'paragraph' });
    e.view.dispatch(e.state.tr.setSelection(TextSelection.create(e.state.doc, e.state.doc.content.size - 1)));
    expect(e.view.dom.innerHTML).toContain('doc-empty');
    expect(e.view.dom.querySelector('p.doc-empty')?.getAttribute('data-placeholder')).toMatch(/press '\/'/);
  });
});
