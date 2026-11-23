'use client';

/**
 * Tables and task lists for the block editor — the two block types a spec/PRD editor can't really do
 * without, and the two the "+" / "/" palette was missing.
 *
 * Written with ZERO new npm dependencies, like the rest of `editor/`:
 *   • `prosemirror-tables` ships inside `@tiptap/pm` (re-exported at `@tiptap/pm/tables`), so the
 *     whole table engine — TableMap, cell selection, Tab-between-cells, add/remove row & column,
 *     merge/split — is already on disk. Only the four Node definitions are ours.
 *   • `tiptap-markdown` resolves markdown specs BY EXTENSION NAME, so naming these nodes exactly
 *     `table` / `taskList` / `taskItem` wires up the parse side for free — markdown-it's default
 *     preset already reads GFM tables, and tiptap-markdown registers `markdown-it-task-lists`.
 *     Task lists also take its serializer as-is; the TABLE serializer is ours (see the note on
 *     Table.addStorage — the built-in one can write the literal text `[table]`).
 *
 * That keeps the contract the whole editor rests on: what a person types is the markdown an agent
 * reads. Anything expressible here must be expressible in GFM, which is why cells hold a single
 * paragraph and merged cells / header columns aren't offered. The read/preview surface needs the
 * matching renderer — see `transformTables` and the task-list rule in `lib/render-markdown.ts`.
 */

import { Node, mergeAttributes, callOrReturn, getExtensionField, type Editor } from '@tiptap/react';
import {
  tableEditing, goToNextCell, addRowBefore, addRowAfter, deleteRow,
  addColumnBefore, addColumnAfter, deleteColumn, deleteTable, isInTable, fixTables,
} from '@tiptap/pm/tables';
import type { Node as PMNode } from '@tiptap/pm/model';
import { Plugin, PluginKey, TextSelection } from '@tiptap/pm/state';

type Attrs = Record<string, unknown>;

// ── table ────────────────────────────────────────────────────────────────────
// `tableRole` is a ProseMirror NodeSpec field that prosemirror-tables reads off the schema; TipTap
// doesn't forward unknown top-level fields, so this extension hoists it for EVERY node (the same
// trick @tiptap/extension-table uses). Without it, tableNodeTypes() can't find the cell types and
// every table command silently no-ops.
export const Table = Node.create({
  name: 'table',
  group: 'block',
  content: 'tableRow+',
  isolating: true,
  tableRole: 'table',

  addOptions() {
    return { HTMLAttributes: {} };
  },

  extendNodeSchema(extension: unknown) {
    const ext = extension as { name: string; options: unknown; storage: unknown };
    const context = { name: ext.name, options: ext.options, storage: ext.storage };
    return { tableRole: callOrReturn(getExtensionField(extension as never, 'tableRole', context)) };
  },

  parseHTML() {
    return [{ tag: 'table' }];
  },

  // The wrapper is what lets a wide table scroll instead of blowing out the document column.
  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['div', { class: 'doc-table-wrap' },
      ['table', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes), ['tbody', 0]]];
  },

  // Our OWN markdown serializer. Inheriting tiptap-markdown's name-keyed `table` spec looked free,
  // but that spec bails to the HTML fallback whenever the table isn't plain GFM (a cell with more
  // than one block, a colspan/rowspan, a header cell in a body row) — and because the editor is
  // configured `html: false`, that fallback writes the literal text `[table]` into the document.
  // One Enter inside a cell would have silently replaced the whole table with "[table]" on save.
  // This version always emits GFM, and escapes `|` inside cells (GFM's `\|`, which the read
  // surface's splitTableRow already understands) so a pipe in a cell can't invent a column.
  addStorage() {
    return {
      markdown: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any) {
          const previousEscape = state.options.escapeExtraCharacters;
          state.options.escapeExtraCharacters = /\|/g;
          state.inTable = true;
          try {
            // eslint-disable-next-line @typescript-eslint/no-explicit-any
            node.forEach((row: any, _offset: number, rowIndex: number) => {
              state.write('| ');
              // eslint-disable-next-line @typescript-eslint/no-explicit-any
              row.forEach((cell: any, _o: number, cellIndex: number) => {
                if (cellIndex) state.write(' | ');
                // Cells hold exactly one paragraph (see TableCell.content), so this can't drop
                // content the way a multi-block cell would.
                const content = cell.firstChild;
                if (content && content.textContent.trim()) state.renderInline(content);
              });
              state.write(' |');
              state.ensureNewLine();
              if (rowIndex === 0) {
                const delimiters: string[] = [];
                row.forEach((cell: PMNode) => delimiters.push(
                  cell.attrs.align === 'center' ? ':---:' : cell.attrs.align === 'right' ? '---:' : cell.attrs.align === 'left' ? ':---' : '---'));
                state.write(`| ${delimiters.join(' | ')} |`);
                state.ensureNewLine();
              }
            });
          } finally {
            state.inTable = false;
            state.options.escapeExtraCharacters = previousEscape;
          }
          state.closeBlock(node);
        },
        parse: {},   // markdown-it parses GFM tables out of the box
      },
    };
  },

  addProseMirrorPlugins() {
    return [
      // Normalise malformed tables — a ragged markdown table (rows of differing width, written by
      // hand or by an agent) would otherwise break TableMap and every table command with it.
      new Plugin({
        key: new PluginKey('docTableFix'),
        appendTransaction: (_trs, _old, state) => fixTables(state),
      }),
      // tableEditing() owns mouse cell-selection and arrow-key movement, so it goes last.
      tableEditing({ allowTableNodeSelection: false }),
    ];
  },

  addKeyboardShortcuts() {
    return {
      Tab: () => {
        const { state, view } = this.editor;
        if (!isInTable(state)) return false;
        // At the last cell, Tab adds a row rather than escaping the table.
        if (!goToNextCell(1)(state, view.dispatch)) {
          return this.editor.chain().focus().command(({ state: s, dispatch }) =>
            addRowAfter(s, dispatch)).command(({ state: s, dispatch }) =>
            goToNextCell(1)(s, dispatch)).run();
        }
        return true;
      },
      'Shift-Tab': () => {
        const { state, view } = this.editor;
        if (!isInTable(state)) return false;
        return goToNextCell(-1)(state, view.dispatch);
      },
    };
  },
});

export const TableRow = Node.create({
  name: 'tableRow',
  content: '(tableCell | tableHeader)*',
  tableRole: 'row',
  parseHTML() { return [{ tag: 'tr' }]; },
  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['tr', mergeAttributes(HTMLAttributes), 0];
  },
});

// Cell attributes mirror prosemirror-tables' own spec — TableMap reads colspan/rowspan directly.
const cellAttributes = () => ({
  align: {
    default: null,
    parseHTML: (element: HTMLElement) => element.style.textAlign || null,
    renderHTML: (attrs: { align?: string }) => ['left', 'right', 'center'].includes(attrs.align ?? '') ? { style: `text-align:${attrs.align}` } : {},
  },
  colspan: { default: 1 },
  rowspan: { default: 1 },
  colwidth: {
    default: null,
    parseHTML: (element: HTMLElement) => {
      const raw = element.getAttribute('colwidth');
      return raw ? raw.split(',').map((v) => parseInt(v, 10)) : null;
    },
  },
});

// `content: 'paragraph'` (not 'block+') on purpose: a GFM cell is a single line, so pressing Enter
// in a cell must not be able to create a second block that markdown cannot represent.
export const TableCell = Node.create({
  name: 'tableCell',
  content: 'paragraph',
  tableRole: 'cell',
  isolating: true,
  addAttributes: cellAttributes,
  parseHTML() { return [{ tag: 'td' }]; },
  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['td', mergeAttributes(HTMLAttributes), 0];
  },
});

export const TableHeader = Node.create({
  name: 'tableHeader',
  content: 'paragraph',
  tableRole: 'header_cell',
  isolating: true,
  addAttributes: cellAttributes,
  parseHTML() { return [{ tag: 'th' }]; },
  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['th', mergeAttributes(HTMLAttributes), 0];
  },
});

export const TABLE_EXTENSIONS = [Table, TableRow, TableCell, TableHeader];

// ── task list ────────────────────────────────────────────────────────────────
// `- [ ] todo` / `- [x] done`. Named taskList/taskItem so tiptap-markdown's built-in specs apply.
export const TaskList = Node.create({
  name: 'taskList',
  group: 'block list',
  content: 'taskItem+',
  parseHTML() { return [{ tag: 'ul[data-type="taskList"]', priority: 51 }]; },
  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['ul', mergeAttributes({ 'data-type': 'taskList' }, HTMLAttributes), 0];
  },
});

export const TaskItem = Node.create({
  name: 'taskItem',
  content: 'paragraph block*',
  defining: true,

  addAttributes() {
    return {
      checked: {
        default: false,
        keepOnSplit: false,
        parseHTML: (element: HTMLElement) => element.getAttribute('data-checked') === 'true',
        renderHTML: (attributes: { checked?: boolean }) => ({ 'data-checked': attributes.checked ? 'true' : 'false' }),
      },
    };
  },

  parseHTML() { return [{ tag: 'li[data-type="taskItem"]', priority: 51 }]; },

  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['li', mergeAttributes({ 'data-type': 'taskItem' }, HTMLAttributes), 0];
  },

  // Like the other lists: Enter starts the next to-do (unticked), Enter on an empty one leaves the
  // list, Tab / Shift+Tab nest and un-nest. Without these, Enter only added a line inside the same
  // to-do. Each returns false outside a to-do, so other blocks keep their own keys.
  addKeyboardShortcuts() {
    return {
      Enter: () => this.editor.commands.splitListItem(this.name),
      Tab: () => this.editor.commands.sinkListItem(this.name),
      'Shift-Tab': () => this.editor.commands.liftListItem(this.name),
    };
  },

  // A node view, because a checkbox painted by renderHTML sits inside contentEditable and can't be
  // toggled: the label/input live OUTSIDE the content hole so clicking one flips the attribute
  // instead of moving the caret.
  addNodeView() {
    return ({ node, editor, getPos }) => {
      const li = document.createElement('li');
      li.dataset.type = 'taskItem';
      li.dataset.checked = node.attrs.checked ? 'true' : 'false';

      const label = document.createElement('label');
      label.contentEditable = 'false';
      const input = document.createElement('input');
      input.type = 'checkbox';
      input.checked = !!node.attrs.checked;
      input.addEventListener('mousedown', (e) => e.preventDefault());
      input.addEventListener('change', () => {
        if (!editor.isEditable) { input.checked = !input.checked; return; }
        const pos = typeof getPos === 'function' ? getPos() : null;
        if (pos == null) return;
        editor.view.dispatch(
          editor.view.state.tr.setNodeMarkup(pos, undefined, { ...node.attrs, checked: input.checked }),
        );
      });
      label.appendChild(input);

      const content = document.createElement('div');
      li.append(label, content);

      return {
        dom: li,
        contentDOM: content,
        update: (updated: PMNode) => {
          if (updated.type.name !== 'taskItem') return false;
          li.dataset.checked = updated.attrs.checked ? 'true' : 'false';
          input.checked = !!updated.attrs.checked;
          return true;
        },
      };
    };
  },
});

export const TASK_EXTENSIONS = [TaskList, TaskItem];

// ── commands used by the palette and the table toolbar ───────────────────────

/** Insert a rows×cols table with a header row, and put the cursor in the first header cell. */
export function insertTable(editor: Editor, rows = 3, cols = 3) {
  const { schema } = editor.state;
  const cellType = schema.nodes.tableCell;
  const headerType = schema.nodes.tableHeader;
  const rowType = schema.nodes.tableRow;
  const tableType = schema.nodes.table;
  if (!cellType || !headerType || !rowType || !tableType) return false;

  const emptyCell = (type: typeof cellType) => type.createAndFill();
  const buildRow = (header: boolean) => rowType.create(
    null,
    Array.from({ length: cols }, () => emptyCell(header ? headerType : cellType)).filter(Boolean) as PMNode[],
  );
  const table = tableType.create(null, [
    buildRow(true),
    ...Array.from({ length: Math.max(1, rows - 1) }, () => buildRow(false)),
  ]);

  const { tr } = editor.state;
  const pos = tr.selection.from;
  tr.replaceSelectionWith(table);
  // …then land inside the first header cell (+3: table → row → cell → paragraph).
  const inside = tr.doc.resolve(Math.min(pos + 3, tr.doc.content.size));
  tr.setSelection(TextSelection.near(inside));
  editor.view.dispatch(tr.scrollIntoView());
  editor.view.focus();
  return true;
}

/**
 * Table actions for the block menu, applied to the table the cursor sits in.
 *
 * Only the ones GFM can express. Merged cells (colspan/rowspan), header COLUMNS and a
 * non-header first row have no markdown representation, so offering them would let a person build
 * a table this editor cannot write back out — and markdown is the contract with the agents.
 * prosemirror-tables still ships those commands if a richer serialization ever lands.
 */
export const TABLE_ACTIONS = [
  { id: 'row-before', label: 'Insert row above', run: addRowBefore },
  { id: 'row-after', label: 'Insert row below', run: addRowAfter },
  { id: 'col-before', label: 'Insert column left', run: addColumnBefore },
  { id: 'col-after', label: 'Insert column right', run: addColumnAfter },
  { id: 'del-row', label: 'Delete row', run: deleteRow, danger: true },
  { id: 'del-col', label: 'Delete column', run: deleteColumn, danger: true },
  { id: 'del-table', label: 'Delete table', run: deleteTable, danger: true },
] as const;

export { isInTable, fixTables };
