'use client';

/**
 * Visual blocks — data model (ER diagram), HTML mockup and Excalidraw drawing, embedded INSIDE a
 * document. Same pattern as the Mermaid block (`mermaid-extension.tsx`): the node stores its fence body
 * as `source`, serializes to a fenced code block (```datamodel / ```mockup / ```excalidraw) so the
 * document stays portable markdown, claims that fence on parse so CodeBlock never sees it, and renders
 * the block with its read-only viewer plus an Edit affordance that opens the full editor in a popup
 * (`visual-block-dialog.tsx`).
 *
 * One factory builds a node per kind (see `lib/editors/registry.tsx` for the kinds and codecs).
 */

import { Node, mergeAttributes, ReactNodeViewRenderer, NodeViewWrapper, type NodeViewProps, type Editor } from '@tiptap/react';
import { NodeSelection } from '@tiptap/pm/state';
import { Pencil, Trash2 } from 'lucide-react';
import { getBlock, listBlocks } from '@/lib/editors/registry';
import type { BlockKind } from '@/lib/editors/types';
import { useIsDark } from '../mermaid-diagram';
import { VisualBlockView } from '../visual-block-view';
import { toast } from 'sonner';
import { currentPos, saveBlockSource } from './node-source';

type Attrs = Record<string, unknown>;

/** What the node view hands up when the user asks to edit a block. */
export interface VisualBlockEditRequest {
  kind: BlockKind;
  source: string;
  apply: (source: string) => void;
}

export interface VisualBlockOptions {
  /** Opened from the node view's Edit button — the host wires this to the popup editor. */
  onEdit?: (req: VisualBlockEditRequest) => void;
}

/** ProseMirror node name for a block kind. */
export const nodeNameFor = (kind: BlockKind) => `visual_${kind}`;

/** A backtick fence longer than any backtick run in the body, so e.g. HTML containing ``` can't close it. */
function fenceFor(body: string): string {
  const longest = Math.max(0, ...(body.match(/`+/g) || []).map((r) => r.length));
  return '`'.repeat(Math.max(3, longest + 1));
}

function createVisualBlock(kind: BlockKind) {
  const def = getBlock(kind);
  const langRe = new RegExp(`(?:^|\\s)language-${def.lang}(?:\\s|$)`);
  return Node.create<VisualBlockOptions>({
    name: nodeNameFor(kind),
    group: 'block',
    atom: true,
    selectable: true,
    draggable: false,

    addOptions() {
      return { onEdit: undefined };
    },

    addAttributes() {
      return {
        source: {
          default: '',
          parseHTML: (el: HTMLElement) => el.textContent ?? '',
          // Source rides in the element's text content (see renderHTML), like the Mermaid block.
          renderHTML: () => ({}),
        },
      };
    },

    parseHTML() {
      return [{ tag: `div[data-visual-block="${kind}"]` }];
    },

    renderHTML({ HTMLAttributes, node }: { HTMLAttributes: Attrs; node: { attrs: { source?: string } } }) {
      return ['div', mergeAttributes({ 'data-visual-block': kind, class: 'doc-visual' }, HTMLAttributes), node.attrs.source || ''];
    },

    addNodeView() {
      return ReactNodeViewRenderer(VisualBlockNodeView);
    },

    addStorage() {
      return {
        markdown: {
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          serialize(state: any, node: any) {
            const body: string = node.attrs.source || '';
            const fence = fenceFor(body);
            state.write(`${fence}${def.lang}\n`);
            state.text(body, false); // false → don't escape markdown inside the fence
            state.ensureNewLine();
            state.write(fence);
            state.closeBlock(node);
          },
          parse: {
            updateDOM(element: HTMLElement) {
              // markdown-it rendered the fence as <pre><code class="language-…">; turn it into this
              // node's <div data-visual-block> before ProseMirror parses, so CodeBlock never claims it.
              element.querySelectorAll('pre > code').forEach((code) => {
                if (!langRe.test(code.getAttribute('class') || '')) return;
                const pre = code.parentElement;
                if (!pre) return;
                const div = element.ownerDocument.createElement('div');
                div.setAttribute('data-visual-block', kind);
                div.textContent = (code.textContent || '').replace(/\n$/, '');
                pre.replaceWith(div);
              });
            },
          },
        },
      };
    },
  });
}

/** One TipTap node per visual block kind — spread into the editor's extensions. */
export function visualBlockExtensions(onEdit: (req: VisualBlockEditRequest) => void) {
  return listBlocks().map((d) => createVisualBlock(d.kind).configure({ onEdit }));
}

// ── node view ──────────────────────────────────────────────────────────────────
function VisualBlockNodeView({ node, editor, selected, getPos, deleteNode, extension }: NodeViewProps) {
  const kind = (extension.name as string).replace(/^visual_/, '') as BlockKind;
  const def = getBlock(kind);
  const Icon = def.icon;
  const source = (node.attrs.source as string) || '';
  const options = extension.options as VisualBlockOptions;
  const editable = editor.isEditable;
  const dark = useIsDark();

  // The block is looked up again on Save (see node-source.ts): writing through this view could be lost.
  const requestEdit = () => {
    const at = currentPos(getPos);
    options.onEdit?.({ kind, source, apply: (next) => { if (!saveBlockSource(editor, node.type.name, source, at, next)) toast.error('This block changed while it was being edited, so the edit was not saved. Open it again to redo it.'); } });
  };
  // Stop mousedown from starting a node selection/drag so the buttons click cleanly.
  const stop = (e: React.MouseEvent) => e.stopPropagation();

  return (
    <NodeViewWrapper className={`doc-mermaid-nv doc-visual-nv${selected ? ' is-selected' : ''}`}>
      {editable && (
        <div className="doc-mermaid-toolbar" contentEditable={false}>
          <span className="doc-mermaid-label"><Icon className="h-3 w-3" /> {def.label}</span>
          <button type="button" className="doc-mermaid-tbtn" title={`Edit ${def.label.toLowerCase()}`}
            onMouseDown={stop} onClick={requestEdit}>
            <Pencil className="h-3 w-3" /> Edit
          </button>
          <button type="button" className="doc-mermaid-tbtn doc-mermaid-tbtn--danger" title={`Delete ${def.label.toLowerCase()}`}
            onMouseDown={stop} onClick={() => deleteNode()}>
            <Trash2 className="h-3 w-3" />
          </button>
        </div>
      )}
      <div contentEditable={false} onDoubleClick={editable ? requestEdit : undefined}>
        <VisualBlockView kind={kind} source={source} dark={dark} />
      </div>
    </NodeViewWrapper>
  );
}

// ── insertion ────────────────────────────────────────────────────────────────
/** Insert a visual block with its starter source at the cursor (replacing an empty paragraph). */
export function insertVisualBlock(editor: Editor, kind: BlockKind): void {
  const source = getBlock(kind).starter();
  editor
    .chain()
    .focus()
    .command(({ tr, state, dispatch }) => {
      const type = state.schema.nodes[nodeNameFor(kind)];
      if (!type) return false;
      const node = type.create({ source });
      const { $from } = state.selection;
      const parent = $from.parent;
      if (parent.type.name === 'paragraph' && parent.content.size === 0) {
        const from = $from.before();
        const to = $from.after();
        if (dispatch) {
          tr.replaceRangeWith(from, to, node);
          try { tr.setSelection(NodeSelection.create(tr.doc, from)); } catch { /* best-effort */ }
        }
      } else if (dispatch) {
        tr.replaceSelectionWith(node);
        try {
          const pos = tr.selection.from - node.nodeSize;
          if (pos >= 0) tr.setSelection(NodeSelection.create(tr.doc, pos));
        } catch { /* best-effort */ }
      }
      return true;
    })
    .run();
}
