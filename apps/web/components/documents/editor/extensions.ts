'use client';

/**
 * Custom TipTap extensions for the documentation.ai-style block editor (atlas — doc editor v2).
 *
 * These are the pieces StarterKit doesn't ship but the editor needs, written with ZERO extra npm
 * dependencies (only @tiptap/core + @tiptap/pm, both already installed) so nothing has to be added
 * to the lockfile:
 *
 *   • RawAngleBrackets — stops the markdown round-trip from HTML-escaping `<` and `>` (see below).
 *   • Placeholder  — a "press '/' for commands" hint on the empty line the cursor is on.
 *   • Link         — a canonical link mark (name "link") so tiptap-markdown round-trips [text](url).
 *   • DocImage     — a block image (name "image") that round-trips ![alt](src) cleanly.
 *   • Callout      — a Note/Tip/Warning/… admonition block that round-trips to GitHub-flavoured
 *                    `> [!TYPE]` blockquotes, so an agent reading/writing the markdown still sees
 *                    plain, portable markdown (the whole point of "works with agents").
 *
 * Everything is markdown-backed: `value` is markdown in, `getMarkdown()` is markdown out. Custom
 * nodes/marks define `storage.markdown.{serialize,parse}` which tiptap-markdown picks up by name.
 */

// Node/Mark/Extension/mergeAttributes come from @tiptap/core, but under pnpm that package isn't a
// direct dependency here — @tiptap/react re-exports all of it (`export * from '@tiptap/core'`), so we
// import from there (already a direct dep). @tiptap/pm IS a direct dep, so ProseMirror imports are direct.
import { Extension, Mark, Node, mergeAttributes } from '@tiptap/react';
import type { Editor } from '@tiptap/react';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import { Decoration, DecorationSet } from '@tiptap/pm/view';
import type { Node as ProseMirrorNode } from '@tiptap/pm/model';
import { slugifyHeading } from '@/components/documents/doc-outline-rail';
import { markdownBreaks } from '@/lib/markdown-breaks';

type Attrs = Record<string, unknown>;

// ── Placeholder ──────────────────────────────────────────────────────────────
// A subtle hint rendered on empty blocks. Shows on the block the cursor sits in (and on the whole
// doc when it's a single empty paragraph) — not on every empty line, so it reads like Notion /
// documentation.ai rather than a wall of ghost text.
export interface PlaceholderOptions {
  placeholder: string;
}

export const Placeholder = Extension.create<PlaceholderOptions>({
  name: 'docPlaceholder',

  addOptions() {
    return { placeholder: "Write something, or press '/' for commands…" };
  },

  addProseMirrorPlugins() {
    const options = this.options;
    const editor = this.editor;
    return [
      new Plugin({
        key: new PluginKey('docPlaceholder'),
        props: {
          decorations: ({ doc, selection }) => {
            if (!editor.isEditable) return null;
            const decorations: Decoration[] = [];
            const { anchor } = selection;
            const isDocEmpty = doc.childCount <= 1 && doc.firstChild?.content.size === 0;

            doc.descendants((node, pos) => {
              // Table cells take plain text only ("/" does nothing there), so they get no hint.
              if (node.type.name === 'tableCell' || node.type.name === 'tableHeader') return false;
              if (!node.isTextblock || node.content.size > 0) return;
              const from = pos;
              const to = pos + node.nodeSize;
              const cursorInside = anchor >= from && anchor < to;
              if (!cursorInside && !isDocEmpty) return;

              const text =
                node.type.name === 'heading'
                  ? `Heading ${node.attrs.level ?? 1}`
                  : options.placeholder;
              decorations.push(
                Decoration.node(from, to, {
                  class: 'doc-empty',
                  'data-placeholder': text,
                }),
              );
            });

            return DecorationSet.create(doc, decorations);
          },
        },
      }),
    ];
  },
});

// ── RawAngleBrackets ─────────────────────────────────────────────────────────
// tiptap-markdown's built-in serializer for the `text` node runs every text run through
// `escapeHTML()` (`.replace(/</g,'&lt;').replace(/>/g,'&gt;')`). Round-tripping a spec through the
// editor therefore rewrites `<Title>` as `&lt;Title&gt;` — placeholders, `<user_id>`, `List<T>` and
// XML/HTML samples all get mangled on the first save, in the very markdown agents read.
//
// The escaping buys nothing here: the editor parses with `html: false` (markdown-it turns raw tags
// into entities on the way IN, so the doc can never hold live HTML), and the read/preview surface
// escapes `& < >` before anything else (`renderMarkdown`). So we restore the plain serializer.
// Implemented as a patch on the `text` extension's storage because that node comes from StarterKit
// and can't be re-declared; tiptap-markdown reads the spec off `storage.markdown` through a getter
// on every serialize, so patching it before the editor is created is enough.
export const RawAngleBrackets = Extension.create({
  name: 'docRawAngleBrackets',
  addStorage() {
    return { markdown: { parse: { setup: markdownBreaks } } };
  },

  // onCreate, not onBeforeCreate: extension storage isn't populated until the editor finishes
  // constructing, and serialization only happens later (on getMarkdown), so this is early enough.
  onCreate() {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const text = this.editor.extensionManager.extensions.find((e) => e.name === 'text') as any;
    if (!text) return;
    if (!text.storage) text.storage = {};
    text.storage.markdown = {
      ...(text.storage.markdown ?? {}),
      // eslint-disable-next-line @typescript-eslint/no-explicit-any
      serialize(state: any, node: any) { state.text(node.text); },
      parse: {},
    };
    // Keep the editor-level storage map pointing at the same object.
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (this.editor.extensionStorage as any).text = text.storage;
    // The built-in table hard-break fallback writes literal HTML; parse only the
    // explicit <br> token above. Longer code fences preserve snippets containing ```.
    for (const name of ['hardBreak', 'codeBlock']) {
      const extension = this.editor.extensionManager.extensions.find((e) => e.name === name);
      if (!extension) continue;
      if (!extension.storage) extension.storage = {};
      extension.storage.markdown = {
        ...(extension.storage.markdown ?? {}),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any, parent: any, index: number) {
          if (name === 'hardBreak') {
            if (state.inTable) state.write('<br>');
            else for (let i = index + 1; i < parent.childCount; i++) {
              if (parent.child(i).type !== node.type) { state.write('\\\n'); break; }
            }
            return;
          }
          const ticks = node.textContent.match(/`+/g) ?? [];
          const fence = '`'.repeat(Math.max(3, ...ticks.map((t: string) => t.length + 1)));
          state.write(fence + (node.attrs.language || '') + '\n');
          state.text(node.textContent, false);
          state.ensureNewLine();
          state.write(fence);
          state.closeBlock(node);
        },
      };
      this.editor.extensionStorage[name] = extension.storage;
    }
  },
});

// ── HeadingOutlineIds ────────────────────────────────────────────────────────
// Decorates each h1/h2 with `id` + `data-outline="sec-<slug>"`, the SAME id the read surface injects
// (`injectHeadingIds`) and the outline rail derives from `parseSections`. Without it, the section
// mini-map can't find any heading while editing, so its active dash never lights and clicking a dash
// does nothing. A decoration (not a stored attribute) keeps the markdown clean and re-derives on every
// change, matching parseSections' top-to-bottom, de-duplicated numbering exactly.
export const HeadingOutlineIds = Extension.create({
  name: 'headingOutlineIds',

  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: new PluginKey('headingOutlineIds'),
        props: {
          decorations: ({ doc }) => {
            const used = new Set<string>();
            const decorations: Decoration[] = [];
            doc.descendants((node, pos) => {
              if (node.type.name !== 'heading') return;
              const level = node.attrs.level ?? 1;
              if (level !== 1 && level !== 2) return;   // the rail only maps h1/h2
              const id = slugifyHeading(node.textContent, used);
              decorations.push(Decoration.node(pos, pos + node.nodeSize, { id, 'data-outline': id }));
            });
            return DecorationSet.create(doc, decorations);
          },
        },
      }),
    ];
  },
});

// ── CommentHighlights ────────────────────────────────────────────────────────
// Paints the amber highlight over every anchored comment's span while editing — the SAME signal the
// read surface draws with <mark class="doc-cmt">. Entering edit mode (now the default for an editable
// doc) used to drop every comment highlight because the block editor had no notion of the document's
// comments; this restores it. An anchor is matched as an exact substring inside a single text block
// (the common "phrase in a paragraph" case). A multi-line / cross-block anchor is skipped rather than
// mis-placed — the same class of limitation the read surface has.
//
// The comment list is external, reactive React state, so it lives in the extension's storage; the
// component pushes updates through `setCommentHighlights`, which also forces a redraw (decorations
// otherwise only recompute when the document itself changes).
export interface CommentAnchor {
  /** The thread's top comment id — carried as `data-thread` so a click can open that thread. */
  id: string;
  anchor_text: string;
  resolved?: boolean;
}

const commentHighlightsKey = new PluginKey<DecorationSet>('commentHighlights');

// A single-line span to highlight, resolved back to its thread. A multi-line anchor (a selection that
// spanned several blocks — e.g. list items or paragraphs) expands into one target PER line, all
// pointing at the same thread id, so the whole commented region lights up instead of nothing.
interface CommentTarget { text: string; id: string; resolved: boolean }

// One highlight per anchored span: longest spans first (so a short span can't pre-empt a longer
// overlapping one), first occurrence only (mirrors the read surface's single indexOf).
function buildCommentDecorations(doc: ProseMirrorNode, comments: CommentAnchor[]): DecorationSet {
  if (!comments.length) return DecorationSet.empty;
  // Expand every anchor into single-line targets, deduped by text — preferring an unresolved thread
  // when the same span is threaded twice. A multi-line anchor contributes each of its non-trivial
  // lines (trimmed) as its own target so per-block matching (below) can place them.
  const byText = new Map<string, CommentTarget>();
  for (const c of comments) {
    if (!c.anchor_text) continue;
    const parts = c.anchor_text.includes('\n')
      ? c.anchor_text.split('\n').map((s) => s.trim()).filter((s) => s.length >= 2)
      : [c.anchor_text];
    for (const text of parts) {
      const prev = byText.get(text);
      if (!prev || (prev.resolved && !c.resolved)) byText.set(text, { text, id: c.id, resolved: !!c.resolved });
    }
  }
  const wanted = [...byText.values()].sort((a, b) => b.text.length - a.text.length);
  const pending = new Set(wanted.map((t) => t.text));
  const decorations: Decoration[] = [];
  doc.descendants((node, pos) => {
    if (pending.size === 0) return false;   // nothing left to place — stop descending
    if (!node.isTextblock) return undefined; // descend into containers (list items, cells, callouts)
    const text = node.textContent;
    if (!text) return undefined;
    const base = pos + 1;                    // first inline position inside a text block
    for (const t of wanted) {
      if (!pending.has(t.text)) continue;
      const idx = text.indexOf(t.text);
      if (idx === -1) continue;
      const from = base + idx;
      decorations.push(Decoration.inline(from, from + t.text.length, {
        class: t.resolved ? 'doc-cmt doc-cmt--resolved' : 'doc-cmt',
        'data-thread': t.id,
      }));
      pending.delete(t.text);
    }
    return undefined;
  });
  return DecorationSet.create(doc, decorations);
}

export const CommentHighlights = Extension.create({
  name: 'commentHighlights',

  addStorage() {
    return { comments: [] as CommentAnchor[] };
  },

  addProseMirrorPlugins() {
    const storage = this.storage as { comments: CommentAnchor[] };
    return [
      new Plugin<DecorationSet>({
        key: commentHighlightsKey,
        state: {
          init: (_config, state) => buildCommentDecorations(state.doc, storage.comments),
          apply(tr, old, _oldState, newState) {
            if (tr.getMeta(commentHighlightsKey) || tr.docChanged) {
              return buildCommentDecorations(newState.doc, storage.comments);
            }
            return old.map(tr.mapping, tr.doc);
          },
        },
        props: {
          decorations(state) { return commentHighlightsKey.getState(state); },
        },
      }),
    ];
  },
});

// Push the current comment list into the editor and force the highlight layer to redraw. Called from
// React whenever the fetched comments change (the decorations otherwise only recompute on doc edits).
export function setCommentHighlights(editor: Editor, comments: CommentAnchor[]): void {
  if (editor.isDestroyed) return;
  const storage = editor.extensionStorage.commentHighlights as { comments: CommentAnchor[] } | undefined;
  if (!storage) return;
  storage.comments = comments;
  editor.view.dispatch(editor.state.tr.setMeta(commentHighlightsKey, true));
}

// ── Link ─────────────────────────────────────────────────────────────────────
// Named "link" so tiptap-markdown attaches its built-in `[text](url)` serialize/parse. Opens in a
// new tab from the read surface; inside the editor a click just places the cursor (edit, don't follow).
export const Link = Mark.create({
  name: 'link',
  priority: 1000,
  keepOnSplit: false,
  inclusive: false,

  addOptions() {
    return { HTMLAttributes: { rel: 'noopener noreferrer nofollow', target: '_blank' } };
  },

  addAttributes() {
    return {
      href: { default: null },
      title: { default: null },
    };
  },

  parseHTML() {
    return [{ tag: 'a[href]:not([data-spec-link])' }];
  },

  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['a', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes), 0];
  },
});

// ── Image (block) ──────────────────────────────────────────────────────────────
// Named "image" so tiptap-markdown recognises it, but we own the markdown serialize so a block image
// emits `![alt](src)` on its own line (closeBlock) instead of being glued to the next paragraph.
export const DocImage = Node.create({
  name: 'image',
  group: 'block',
  atom: true,
  draggable: true,
  selectable: true,

  addOptions() {
    return { HTMLAttributes: { class: 'doc-img' } };
  },

  addAttributes() {
    return {
      src: { default: null },
      alt: { default: null },
      title: { default: null },
    };
  },

  parseHTML() {
    return [{ tag: 'img[src]' }];
  },

  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['img', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes)];
  },

  addStorage() {
    return {
      markdown: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any) {
          const alt = String(node.attrs.alt || '');
          const src = String(node.attrs.src || '');
          const title = node.attrs.title ? ` "${String(node.attrs.title).replace(/"/g, '\\"')}"` : '';
          state.write(`![${alt.replace(/[[\]]/g, '')}](${src}${title})`);
          state.closeBlock(node);
        },
        parse: {},
      },
    };
  },
});

// ── Callout ──────────────────────────────────────────────────────────────────
export const CALLOUT_TYPES = ['note', 'info', 'tip', 'success', 'warning', 'danger'] as const;
export type CalloutType = (typeof CALLOUT_TYPES)[number];

function normalizeCalloutType(raw: string): CalloutType {
  const t = (raw || '').toLowerCase();
  const map: Record<string, CalloutType> = {
    note: 'note', info: 'info', information: 'info', tip: 'tip', hint: 'tip',
    success: 'success', check: 'success', ok: 'success',
    warning: 'warning', warn: 'warning', caution: 'warning',
    danger: 'danger', error: 'danger', important: 'danger',
  };
  return map[t] ?? 'note';
}

// A Note/Tip/Warning admonition. Round-trips to GitHub-flavoured markdown:
//     > [!TIP]
//     > body text…
// On the way in, markdown-it renders that as a <blockquote>; our parse.updateDOM hook rewrites any
// blockquote whose first line is `[!TYPE]` into <div data-callout="type"> which parseHTML then claims.
export const Callout = Node.create({
  name: 'callout',
  group: 'block',
  content: 'block+',
  defining: true,

  addAttributes() {
    return {
      type: {
        default: 'note',
        parseHTML: (el: HTMLElement) => normalizeCalloutType(el.getAttribute('data-callout') || 'note'),
        renderHTML: (attrs: { type?: string }) => ({ 'data-callout': attrs.type ?? 'note' }),
      },
    };
  },

  parseHTML() {
    return [{ tag: 'div[data-callout]' }];
  },

  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['div', mergeAttributes({ class: 'doc-callout' }, HTMLAttributes), 0];
  },

  addStorage() {
    return {
      markdown: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any) {
          const type = normalizeCalloutType(node.attrs.type).toUpperCase();
          state.wrapBlock('> ', null, node, () => {
            state.write(`[!${type}]`);
            state.ensureNewLine();
            state.renderContent(node);
          });
        },
        parse: {
          // eslint-disable-next-line @typescript-eslint/no-explicit-any
          updateDOM(element: HTMLElement) {
            element.querySelectorAll('blockquote').forEach((bq) => {
              const firstP = bq.querySelector('p');
              const raw = firstP?.textContent ?? '';
              const m = raw.match(/^\s*\[!(\w+)\]\s*/);
              if (!firstP || !m) return;
              // Strip the `[!TYPE]` marker (and an immediately-following <br>) from the first line.
              firstP.innerHTML = firstP.innerHTML.replace(/^\s*\[!\w+\]\s*(<br\s*\/?>)?\s*/i, '');
              if (!firstP.textContent?.trim() && !firstP.querySelector('img')) firstP.remove();
              const div = element.ownerDocument.createElement('div');
              div.setAttribute('data-callout', normalizeCalloutType(m[1]));
              while (bq.firstChild) div.appendChild(bq.firstChild);
              bq.replaceWith(div);
            });
          },
        },
      },
    };
  },
});

// ── Collapsible section ──────────────────────────────────────────────────────
// A section that opens and closes on the read surface. Its first line is the title. Round-trips to markdown
// the same way callouts do, so it stays plain text an agent can read:
//     > [!DETAILS]
//     > Section title
//     >
//     > body…
// The read surface (lib/render-markdown) turns that into <details><summary>Section title</summary>…</details>.
// In the editor it is always open, with the title line styled as the summary. Must be listed BEFORE Callout,
// so Callout's blockquote rewrite never sees a [!DETAILS] block.
export const Details = Node.create({
  name: 'details',
  group: 'block',
  content: 'block+',
  defining: true,

  parseHTML() {
    return [{ tag: 'div[data-details]' }];
  },

  renderHTML({ HTMLAttributes }: { HTMLAttributes: Attrs }) {
    return ['div', mergeAttributes({ class: 'doc-details', 'data-details': '' }, HTMLAttributes), 0];
  },

  addStorage() {
    return {
      markdown: {
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        serialize(state: any, node: any) {
          state.wrapBlock('> ', null, node, () => {
            state.write('[!DETAILS]');
            state.ensureNewLine();
            state.renderContent(node);
          });
        },
        parse: {
          updateDOM(element: HTMLElement) {
            element.querySelectorAll('blockquote').forEach((bq) => {
              const firstP = bq.querySelector('p');
              const raw = firstP?.textContent ?? '';
              if (!firstP || !/^\s*\[!details\]/i.test(raw)) return;
              firstP.innerHTML = firstP.innerHTML.replace(/^\s*\[!details\]\s*(<br\s*\/?>)?\s*/i, '');
              if (!firstP.textContent?.trim()) firstP.remove();
              const div = element.ownerDocument.createElement('div');
              div.setAttribute('data-details', '');
              while (bq.firstChild) div.appendChild(bq.firstChild);
              bq.replaceWith(div);
            });
          },
        },
      },
    };
  },
});

// ── InlineSlot ───────────────────────────────────────────────────────────────
// A place INSIDE the document flow where React can render a comment box or a comment thread, the way
// GitHub opens a review comment between two lines of a diff: the text below moves down to make room
// instead of being covered. It is a ProseMirror widget (not part of the document, never saved) placed
// right after a text line; React renders into its element with a portal. The position is mapped through
// every edit, so typing elsewhere keeps the box under its line.
//
//   setInlineSlot(editor, pos)  — open the slot just after document position `pos` (null closes it)
//   inlineSlotElement(editor)   — the element to portal into
const inlineSlotKey = new PluginKey<number | null>('inlineSlot');

export const InlineSlot = Extension.create<Record<string, never>, { el: HTMLElement | null }>({
  name: 'inlineSlot',

  addStorage() {
    return { el: null };
  },

  addProseMirrorPlugins() {
    const storage = this.storage;
    const element = () => slotElementFor(storage);
    return [
      new Plugin<number | null>({
        key: inlineSlotKey,
        state: {
          init: () => null,
          apply(tr, pos) {
            const meta = tr.getMeta(inlineSlotKey);
            if (meta !== undefined) return meta as number | null;
            if (pos == null) return null;
            const mapped = tr.mapping.mapResult(pos);
            return mapped.deleted ? null : mapped.pos;
          },
        },
        props: {
          decorations(state) {
            const pos = inlineSlotKey.getState(state);
            if (pos == null || pos > state.doc.content.size) return DecorationSet.empty;
            return DecorationSet.create(state.doc, [
              // stopEvent: typing, clicks and drags inside the box belong to the box, not the editor.
              Decoration.widget(pos, element, { key: 'inline-slot', side: 1, ignoreSelection: true, stopEvent: () => true }),
            ]);
          },
        },
      }),
    ];
  },
});

export function setInlineSlot(editor: Editor, pos: number | null): void {
  if (editor.isDestroyed) return;
  const cur = inlineSlotKey.getState(editor.state);
  if (cur === pos) return;
  editor.view.dispatch(editor.state.tr.setMeta(inlineSlotKey, pos).setMeta('addToHistory', false));
}

function slotElementFor(storage: { el: HTMLElement | null }): HTMLElement {
  if (!storage.el) {
    const el = document.createElement('div');
    el.className = 'doc-inline-slot';
    el.contentEditable = 'false';
    el.setAttribute('data-inline-slot', '');
    storage.el = el;
  }
  return storage.el;
}

export function inlineSlotElement(editor: Editor | null): HTMLElement | null {
  const storage = (editor?.storage as unknown as Record<string, { el: HTMLElement | null }> | undefined)?.inlineSlot;
  return storage ? slotElementFor(storage) : null;
}

/** The position just after the text line that `pos` is in (where an inline box opens), or null. */
export function afterLine(editor: Editor, pos: number): number | null {
  const doc = editor.state.doc;
  const $p = doc.resolve(Math.max(0, Math.min(pos, doc.content.size)));
  let d = $p.depth;
  while (d > 0 && !$p.node(d).isTextblock) d--;
  if (d === 0) return $p.depth > 0 ? $p.after(1) : null;
  return $p.after(d);
}
