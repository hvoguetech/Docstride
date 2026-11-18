'use client';

/**
 * Mermaid — a block node for the documentation.ai-style editor that stores a diagram as a plain
 * ```mermaid fenced code block (markdown in, markdown out, exactly like every other block here) but
 * renders it as a picture with an Edit affordance. Picking "Diagram" from the / or + palette drops a
 * starter diagram in; clicking Edit on it opens the popup editor (see `mermaid-editor-dialog.tsx`).
 *
 * It follows the same "own your markdown serialize/parse" pattern as Callout / DocImage in
 * `extensions.ts`, importing only from `@tiptap/react` + `@tiptap/pm` (no new editor deps):
 *   • serialize → writes a ```mermaid fence, so an agent reading the doc sees portable markdown;
 *   • parse.updateDOM → rewrites markdown-it's `<pre><code class="language-mermaid">` into a
 *     `<div data-mermaid>` that parseHTML claims, so CodeBlock never grabs a mermaid fence;
 *   • addNodeView → a React node view drawing the diagram + toolbar.
 */

import { Node, mergeAttributes, ReactNodeViewRenderer, NodeViewWrapper, type NodeViewProps, type Editor } from '@tiptap/react';
import { NodeSelection } from '@tiptap/pm/state';
import { Pencil, Trash2, Workflow } from 'lucide-react';
import { MermaidDiagram } from '../mermaid-diagram';
import { toast } from 'sonner';
import { currentPos, saveBlockSource } from './node-source';

type Attrs = Record<string, unknown>;

/** What the node view hands up when the user asks to edit a diagram. */
export interface MermaidEditRequest {
  source: string;
  apply: (source: string) => void;
}

export interface MermaidOptions {
  /** Opened from the node view's Edit button — the host wires this to the popup editor. */
  onEdit?: (req: MermaidEditRequest) => void;
}

const LANG_MERMAID = /(?:^|\s)language-mermaid(?:\s|$)/;

export const Mermaid = Node.create<MermaidOptions>({
  name: 'mermaid',
  group: 'block',
  atom: true,
  selectable: true,
  // Not draggable from the node itself — the left-gutter grip moves it (like every other block), which
  // keeps the diagram body and its toolbar buttons freely clickable.
  draggable: false,

  addOptions() {
    return { onEdit: undefined };
  },

  addAttributes() {
    return {
      source: {
        default: '',
        parseHTML: (el: HTMLElement) => el.getAttribute('data-source') ?? el.textContent ?? '',
        // Source rides in the element's text content (see renderHTML) — not a data attribute — so it
        // round-trips cleanly through internal copy/paste and drag without attribute-escaping games.
        renderHTML: () => ({}),
      },
    };
  },

  parseHTML() {
    return [{ tag: 'div[data-mermaid]' }];
  },

  renderHTML({ HTMLAttributes, node }: { HTMLAttributes: Attrs; node: { attrs: { source?: string } } }) {
    return ['div', mergeAttributes({ 'data-mermaid': '', class: 'doc-mermaid' }, HTMLAttributes), node.attrs.source || ''];
  },

  addNodeView() {
    return ReactNodeViewRenderer(MermaidNodeView);
  },

  addStorage() {
    return {
      markdown: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any) {
          state.write('```mermaid\n');
          state.text(node.attrs.source || '', false); // false → don't escape markdown inside the fence
          state.ensureNewLine();
          state.write('```');
          state.closeBlock(node);
        },
        parse: {
          updateDOM(element: HTMLElement) {
            // markdown-it rendered ```mermaid as <pre><code class="language-mermaid">…</code></pre>.
            // Rewrite it into a <div data-mermaid> holding the source, before ProseMirror parses — so
            // this node claims it and StarterKit's CodeBlock never sees a mermaid fence.
            element.querySelectorAll('pre > code').forEach((code) => {
              if (!LANG_MERMAID.test(code.getAttribute('class') || '')) return;
              const pre = code.parentElement;
              if (!pre) return;
              const div = element.ownerDocument.createElement('div');
              div.setAttribute('data-mermaid', '');
              div.textContent = code.textContent || '';
              pre.replaceWith(div);
            });
          },
        },
      },
    };
  },
});

// ── node view ──────────────────────────────────────────────────────────────────
function MermaidNodeView({ node, editor, selected, getPos, deleteNode, extension }: NodeViewProps) {
  const source = (node.attrs.source as string) || '';
  const options = extension.options as MermaidOptions;
  const editable = editor.isEditable;

  // The block is looked up again on Save (see node-source.ts): writing through this view could be lost.
  const requestEdit = () => {
    const at = currentPos(getPos);
    options.onEdit?.({ source, apply: (next) => { if (!saveBlockSource(editor, node.type.name, source, at, next)) toast.error('This block changed while it was being edited, so the edit was not saved. Open it again to redo it.'); } });
  };

  // Stop mousedown from starting a node selection/drag so the buttons click cleanly.
  const stop = (e: React.MouseEvent) => e.stopPropagation();

  return (
    <NodeViewWrapper className={`doc-mermaid-nv${selected ? ' is-selected' : ''}`}>
      {editable && (
        <div className="doc-mermaid-toolbar" contentEditable={false}>
          <span className="doc-mermaid-label"><Workflow className="h-3 w-3" /> Diagram</span>
          <button type="button" className="doc-mermaid-tbtn" title="Edit diagram"
            onMouseDown={stop} onClick={requestEdit}>
            <Pencil className="h-3 w-3" /> Edit
          </button>
          <button type="button" className="doc-mermaid-tbtn doc-mermaid-tbtn--danger" title="Delete diagram"
            onMouseDown={stop} onClick={() => deleteNode()}>
            <Trash2 className="h-3 w-3" />
          </button>
        </div>
      )}
      <MermaidDiagram source={source} onEmptyClick={editable ? requestEdit : undefined} />
    </NodeViewWrapper>
  );
}

// ── insertion ────────────────────────────────────────────────────────────────
/**
 * Insert a mermaid diagram at the cursor. If the cursor is on an empty paragraph (the common case —
 * a blank line, or the block the "+" handle just seeded), that paragraph is REPLACED so we don't
 * leave a stray empty line; otherwise the node is inserted at the selection. The new node is selected
 * so the block handle appears on it right away.
 */
export function insertMermaid(editor: Editor, source: string): void {
  editor
    .chain()
    .focus()
    .command(({ tr, state, dispatch }) => {
      const type = state.schema.nodes.mermaid;
      if (!type) return false;
      const node = type.create({ source });
      const { $from } = state.selection;
      const parent = $from.parent;
      if (parent.type.name === 'paragraph' && parent.content.size === 0) {
        const from = $from.before();
        const to = $from.after();
        if (dispatch) {
          tr.replaceRangeWith(from, to, node);
          try { tr.setSelection(NodeSelection.create(tr.doc, from)); } catch { /* selection is best-effort */ }
        }
      } else if (dispatch) {
        tr.replaceSelectionWith(node);
        try {
          const pos = tr.selection.from - node.nodeSize;
          if (pos >= 0) tr.setSelection(NodeSelection.create(tr.doc, pos));
        } catch { /* selection is best-effort */ }
      }
      return true;
    })
    .run();
}
