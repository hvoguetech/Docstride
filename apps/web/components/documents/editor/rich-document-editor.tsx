'use client';

/**
 * RichDocumentEditor — the documentation.ai-style block editor for the canonical document surface.
 *
 * A real WYSIWYG editor (TipTap / ProseMirror), markdown-backed so agents keep working: `value` is
 * markdown in, `onChange` emits markdown out. On top of plain contentEditable it adds:
 *
 *   • click anywhere → edit directly (it's one editable surface, no "edit mode" gate);
 *   • highlight text → a floating BubbleMenu: format + turn-into + link, plus **Comment** (anchored
 *     to the selection) and **Add to chat** (drops the quote into the doc's AI rail) — the same two
 *     collaboration actions the read surface offers, so they don't disappear the moment you edit;
 *   • hover a line → a "+" / grip handle in the left gutter. "+" opens the SAME block palette "/"
 *     does (Heading, list, quote, code, divider, table, to-do, callout, image…) so you pick WHAT to
 *     add, not just where; the grip **drags the block to reorder it** and click-opens block actions;
 *   • "/" anywhere opens the palette inline.
 *
 * Rich blocks (headings, lists, quote, code, divider, callout, image, tables, task lists, links) all
 * round-trip through markdown, so what a person types here is exactly what an agent reads and rewrites.
 */

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent as ReactMouseEvent, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useEditor, EditorContent, BubbleMenu, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import Collaboration from '@tiptap/extension-collaboration';
import CollaborationCursor from '@tiptap/extension-collaboration-cursor';
import { initialsOf, type LiveDoc, type LiveUser } from './live-doc';
import { Markdown } from 'tiptap-markdown';
import { NodeSelection, TextSelection } from '@tiptap/pm/state';
import { Placeholder, Link, DocImage, Callout, RawAngleBrackets, HeadingOutlineIds, CommentHighlights, setCommentHighlights, InlineSlot, setInlineSlot, inlineSlotElement, afterLine, CALLOUT_TYPES, type CalloutType, type CommentAnchor } from './extensions';
import {
  TABLE_EXTENSIONS, TASK_EXTENSIONS, TABLE_ACTIONS, insertTable, isInTable,
} from './table-extensions';
import { Mermaid, insertMermaid, type MermaidEditRequest } from './mermaid-extension';
import { MermaidEditorDialog, type MermaidDialogState } from '../mermaid-editor-dialog';
import { DEFAULT_MERMAID_SOURCE } from '@/lib/mermaid';
import { visualBlockExtensions, insertVisualBlock, nodeNameFor, type VisualBlockEditRequest } from './visual-block-extension';
import { VisualBlockDialog, type VisualBlockDialogState } from '../visual-block-dialog';
import { listBlocks } from '@/lib/editors/registry';
import { cn } from '@/lib/utils';
import { CommentComposer } from '../comment-composer';
import { EditorStyles } from './editor-styles';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { toast } from 'sonner';
import {
  Bold, Italic, Strikethrough, Code as CodeIcon, Link as LinkIcon, Heading1, Heading2, Heading3,
  List, ListOrdered, Quote, Code2, Minus, Image as ImageIcon, Info, Lightbulb, AlertTriangle,
  AlertOctagon, CheckCircle2, Pilcrow, Plus, GripVertical, Copy, Trash2, ArrowUp, ArrowDown,
  Type as TypeIcon, ChevronRight, Table as TableIcon, ListChecks, MessageSquarePlus, Sparkles,
  Heading4, Grid3x3, Workflow,
} from 'lucide-react';

// ── slash / turn-into command catalogue ──────────────────────────────────────
type Cmd = {
  id: string;
  title: string;
  hint: string;
  keywords: string;
  icon: React.ComponentType<{ className?: string }>;
  run: (editor: Editor) => void;
  group: 'basic' | 'blocks' | 'callout';
  /** Available in the block menu's "Turn into" submenu (a table can't be a "turn into" target). */
  turnInto?: boolean;
};

const insertCallout = (editor: Editor, type: CalloutType) =>
  editor
    .chain()
    .focus()
    .insertContent({ type: 'callout', attrs: { type }, content: [{ type: 'paragraph' }] })
    .run();

const CALLOUT_META: Record<CalloutType, { label: string; icon: Cmd['icon'] }> = {
  note: { label: 'Note', icon: Info },
  info: { label: 'Info', icon: Info },
  tip: { label: 'Tip', icon: Lightbulb },
  success: { label: 'Success', icon: CheckCircle2 },
  warning: { label: 'Warning', icon: AlertTriangle },
  danger: { label: 'Danger', icon: AlertOctagon },
};

const COMMANDS: Cmd[] = [
  { id: 'p', title: 'Text', hint: 'Plain paragraph', keywords: 'text paragraph body p', icon: Pilcrow, group: 'basic', turnInto: true,
    run: (e) => e.chain().focus().setParagraph().run() },
  { id: 'h1', title: 'Heading 1', hint: 'Big section heading', keywords: 'h1 title heading', icon: Heading1, group: 'basic', turnInto: true,
    run: (e) => e.chain().focus().setNode('heading', { level: 1 }).run() },
  { id: 'h2', title: 'Heading 2', hint: 'Medium heading', keywords: 'h2 heading subtitle', icon: Heading2, group: 'basic', turnInto: true,
    run: (e) => e.chain().focus().setNode('heading', { level: 2 }).run() },
  { id: 'h3', title: 'Heading 3', hint: 'Small heading', keywords: 'h3 heading', icon: Heading3, group: 'basic', turnInto: true,
    run: (e) => e.chain().focus().setNode('heading', { level: 3 }).run() },
  { id: 'h4', title: 'Heading 4', hint: 'Sub-subsection heading', keywords: 'h4 heading', icon: Heading4, group: 'basic', turnInto: true,
    run: (e) => e.chain().focus().setNode('heading', { level: 4 }).run() },
  { id: 'ul', title: 'Bulleted list', hint: 'A simple bullet list', keywords: 'ul bullet unordered list', icon: List, group: 'blocks', turnInto: true,
    run: (e) => e.chain().focus().toggleBulletList().run() },
  { id: 'ol', title: 'Numbered list', hint: 'An ordered list', keywords: 'ol ordered numbered list', icon: ListOrdered, group: 'blocks', turnInto: true,
    run: (e) => e.chain().focus().toggleOrderedList().run() },
  { id: 'todo', title: 'To-do list', hint: 'A checklist — `- [ ] item`', keywords: 'todo task checklist checkbox tick acceptance criteria', icon: ListChecks, group: 'blocks',
    run: (e) => toggleTaskList(e) },
  { id: 'table', title: 'Table', hint: '3 × 3 with a header row', keywords: 'table grid rows columns matrix tabs', icon: TableIcon, group: 'blocks',
    run: (e) => { insertTable(e, 3, 3); } },
  { id: 'quote', title: 'Quote', hint: 'Capture a quotation', keywords: 'quote blockquote', icon: Quote, group: 'blocks', turnInto: true,
    run: (e) => e.chain().focus().toggleBlockquote().run() },
  { id: 'code', title: 'Code block', hint: 'A fenced code block', keywords: 'code snippet pre fenced', icon: Code2, group: 'blocks', turnInto: true,
    run: (e) => e.chain().focus().toggleCodeBlock().run() },
  { id: 'mermaid', title: 'Diagram', hint: 'Flowchart, sequence, ERD, architecture…', keywords: 'diagram mermaid flowchart sequence architecture flow chart erd uml graph state gantt nodes journey', icon: Workflow, group: 'blocks',
    run: (e) => insertMermaid(e, DEFAULT_MERMAID_SOURCE) },
  // Visual blocks (data model / mockup / drawing) — stored as ```datamodel / ```mockup / ```excalidraw fences.
  ...listBlocks().map((b): Cmd => ({
    id: `visual-${b.kind}`, title: b.label, hint: b.hint, keywords: b.keywords, icon: b.icon, group: 'blocks',
    run: (e) => insertVisualBlock(e, b.kind),
  })),
  { id: 'hr', title: 'Divider', hint: 'A horizontal rule', keywords: 'divider hr rule separator line', icon: Minus, group: 'blocks',
    run: (e) => e.chain().focus().setHorizontalRule().run() },
  { id: 'img', title: 'Image', hint: 'Embed by URL', keywords: 'image picture photo img', icon: ImageIcon, group: 'blocks',
    run: () => {} }, // The component opens the accessible URL dialog.
  ...CALLOUT_TYPES.map((t): Cmd => ({
    id: `callout-${t}`, title: `${CALLOUT_META[t].label} callout`, hint: 'Highlighted admonition',
    keywords: `callout admonition ${t} ${CALLOUT_META[t].label}`, icon: CALLOUT_META[t].icon, group: 'callout',
    run: (e) => insertCallout(e, t),
  })),
];

// Wrap the current block(s) in a task list. There's no toggleTaskList command (these nodes are
// hand-rolled), so lift out of any list first, then wrap paragraph → taskItem → taskList.
function toggleTaskList(editor: Editor) {
  if (editor.isActive('taskList')) {
    editor.chain().focus().liftListItem('taskItem').run();
    return;
  }
  editor.chain().focus()
    .insertContent({
      type: 'taskList',
      content: [{ type: 'taskItem', attrs: { checked: false }, content: [{ type: 'paragraph' }] }],
    })
    .run();
}

// ── block-handle geometry helpers ────────────────────────────────────────────
type BlockRange = { from: number; to: number };

// Absolute [from,to] of the top-level child that contains `pos`.
function topBlockRangeAt(editor: Editor, pos: number): BlockRange | null {
  try {
    const $pos = editor.state.doc.resolve(Math.max(1, Math.min(pos, editor.state.doc.content.size)));
    const index = $pos.index(0);
    let from = 0;
    for (let i = 0; i < index; i++) from += editor.state.doc.child(i).nodeSize;
    const node = editor.state.doc.child(index);
    return { from, to: from + node.nodeSize };
  } catch {
    return null;
  }
}

// The text line (paragraph, heading or list item's paragraph) that document position `pos` is in —
// its start position and its plain text — or null for code, tables and anything without text.
function lineAt(editor: Editor, pos: number): { start: number; text: string } | null {
  const doc = editor.state.doc;
  const $p = doc.resolve(Math.max(1, Math.min(pos, doc.content.size)));
  let d = $p.depth;
  while (d > 0 && !$p.node(d).isTextblock) d--;
  if (d === 0) return null;
  for (let k = d; k > 0; k--) {
    const name = $p.node(k).type.name;
    if (name === 'codeBlock' || name.startsWith('table')) return null;
  }
  const text = $p.node(d).textContent.replace(/\s+/g, ' ').trim();
  return text.length >= 2 ? { start: $p.before(d), text } : null;
}

// ── main component ────────────────────────────────────────────────────────────
export interface RichDocumentEditorProps {
  value: string;
  onChange?: (markdown: string) => void;
  editable?: boolean;
  className?: string;
  autofocus?: boolean;
  /** Selection → the document's AI rail, as a quoted reference. Mirrors the read surface's prop. */
  onAddToChat?: (quote: string) => void;
  /** A new anchored comment (from a selection, or from a line's comment button). Resolves when the
   *  comment has been posted — `false` means it was NOT posted, so the comment box stays open. */
  onAddComment?: (quote: string, body: string, attachmentIds: string[]) => Promise<boolean | void> | boolean | void;
  /** Whether the viewer may comment at all (mirrors DocumentReadingSurface's `canComment`). */
  canComment?: boolean;
  /** Existing anchored comments to paint as inline highlights (the same signal the read surface draws). */
  comments?: CommentAnchor[];
  /** Click on a comment highlight → its thread id + the highlight's screen rect (to anchor a popover). */
  onCommentClick?: (threadId: string, rect: DOMRect) => void;
  /** An open comment thread to show INSIDE the document, under the line of its highlight (GitHub-style:
   *  the text below moves down instead of being covered). Hidden while a new comment box is open. */
  inlineThread?: { id: string; node: ReactNode } | null;
  /** Workspace slug — powers the @mention typeahead in the inline comment composer. */
  slug?: string;
  /** Where the comment box uploads files (`/workspaces/<slug>/documents/<id>/attachments`); without it the box takes none. */
  commentUploadPath?: string;
  /** Live co-editing (see live-doc.tsx). When set, the shared document owns the content — `value` is only used
   *  to fill a brand-new shared document — and other people's cursors, selections and margin markers show.
   *  The editor must be re-mounted (new `key`) when this switches on or off. */
  live?: LiveDoc;
  /** Live: replace the shared text for everyone (Discard → back to the published version). Applied once;
   *  `onLiveResetDone` is called right after so the parent can clear it. */
  liveReset?: string | null;
  onLiveResetDone?: () => void;
}

// A collaborator's cursor: a thin coloured bar with their name ("bob is typing…" while they type).
function renderCaret(user: LiveUser & { [k: string]: unknown }): HTMLElement {
  const caret = document.createElement('span');
  caret.className = 'collaboration-cursor__caret';
  caret.style.borderColor = user.color;
  caret.dataset.userId = String(user.id ?? '');
  const label = document.createElement('span');
  label.className = 'collaboration-cursor__label';
  label.style.backgroundColor = user.color;
  label.textContent = user.typing ? `${user.name} is typing…` : user.name;
  caret.appendChild(label);
  return caret;
}

type MarginMarker = { top: number; people: { id: string; name: string; color: string }[] };

type SlashState = {
  from: number; to: number; query: string; index: number; left: number; top: number;
  // Opened by the gutter "+" rather than by a typed "/". There is no "/" character in the document
  // in this mode — `from` is the start of the paragraph "+" created and the query is simply what
  // has been typed since — so nothing can be left behind as stray text. `para` is that paragraph's
  // position, removed again if the palette is dismissed while it is still empty.
  forced?: boolean; para?: number;
} | null;
// `dom` is kept alongside the range so the range can be RE-DERIVED when the handle is finally used:
// the cached [from,to] goes stale the moment anything edits the document above this block (notably
// the "+" scaffolding being cleaned up), and acting on a stale offset edits the wrong block.
type HandleState = { top: number; lineH: number; block: BlockRange; dom: HTMLElement | null } | null;

export function RichDocumentEditor({
  value, onChange, editable = true, className, autofocus,
  onAddToChat, onAddComment, canComment = false, comments, onCommentClick, inlineThread, slug, commentUploadPath,
  live, liveReset, onLiveResetDone,
}: RichDocumentEditorProps) {
  // Live co-editing: shared content + everyone's cursors. `live` is fixed for this editor's lifetime (the
  // parent re-mounts the editor when live editing switches on or off), so reading it at creation is safe.
  const liveRef = useRef(live);
  liveRef.current = live;
  const typingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const typingRef = useRef(false);
  const lastEmitted = useRef<string | null>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const editorRef = useRef<Editor | null>(null);
  const { prompt, node: imageDialog } = useDialogs();
  const [slash, setSlash] = useState<SlashState>(null);
  const [handle, setHandle] = useState<HandleState>(null);
  // The comment button for the line under the pointer, and the comment box once it is opened.
  // `top`s are relative to the editor wrapper; the box sits just under the line (or the selection).
  const [lineHover, setLineHover] = useState<{ top: number; lineH: number; bottom: number; text: string; start: number } | null>(null);
  const [commentBox, setCommentBox] = useState<{ pos: number; quote: string } | null>(null);
  const lineHideTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [blockMenu, setBlockMenu] = useState<{ top: number; left: number; block: BlockRange } | null>(null);
  // The Mermaid diagram editor popup. Opened from a diagram block's Edit button — the block calls
  // through a stable ref (the extension is built once, so it can't close over React state directly).
  const [mermaidDialog, setMermaidDialog] = useState<MermaidDialogState | null>(null);
  // The visual block editor popup (data model / mockup / drawing), opened from a block's Edit button.
  const [visualDialog, setVisualDialog] = useState<VisualBlockDialogState | null>(null);
  const requestVisualEditRef = useRef<(req: VisualBlockEditRequest) => void>(() => {});
  requestVisualEditRef.current = (req) =>
    setVisualDialog({ kind: req.kind, initialSource: req.source, onSave: req.apply });
  const requestMermaidEditRef = useRef<(req: MermaidEditRequest) => void>(() => {});
  requestMermaidEditRef.current = (req) =>
    setMermaidDialog({ title: 'Edit diagram', initialSource: req.source, onSave: req.apply });
  const slashRef = useRef<SlashState>(null);
  slashRef.current = slash;
  // Set while an HTML5 drag is in flight, so the hover tracker doesn't fight the drag.
  const draggingRef = useRef(false);

  // Dismiss the palette. For a "+"-opened one, take the paragraph it created back out — but only
  // while it is still empty: once something has been typed there, that is the person's content.
  const closeSlash = useCallback(() => {
    const s = slashRef.current;
    // Null the REF synchronously, not just the state: deleting the paragraph below dispatches a
    // transaction, whose onUpdate re-enters recomputeSlash before React has re-rendered. Without
    // this it would still see the forced state and try to delete the paragraph a second time —
    // by then a different node sits at that position.
    slashRef.current = null;
    setSlash(null);
    const ed = editorRef.current;
    if (!ed || !s?.forced || s.para == null) return;
    try {
      const node = ed.state.doc.nodeAt(s.para);
      if (node && node.type.name === 'paragraph' && node.content.size === 0) {
        // no .focus() — dismissing by clicking elsewhere shouldn't yank the caret back here
        ed.chain().deleteRange({ from: s.para, to: s.para + node.nodeSize }).run();
      }
    } catch { /* the doc moved on; leave it alone */ }
  }, []);

  // Delete the typed query and run a command. Reads editor + slash from refs so it stays correct
  // whether called from a mouse click or the (once-bound) keydown handler.
  const applyCommand = useCallback((item: Cmd) => {
    const ed = editorRef.current;
    const s = slashRef.current;
    if (!ed) return;
    slashRef.current = null;   // see closeSlash: guard against a re-entrant recompute
    setSlash(null);            // not closeSlash: the paragraph becomes the picked block, so it stays
    if (s && s.to > s.from) ed.chain().focus().deleteRange({ from: s.from, to: s.to }).run();
    if (item.id === 'img') {
      void prompt({ title: 'Insert image', label: 'Image URL', placeholder: 'https://example.com/image.png', confirmText: 'Insert image' }).then((src) => {
        if (!src || ed.isDestroyed) return;
        try {
          const url = new URL(src, window.location.href);
          if (!['http:', 'https:'].includes(url.protocol)) throw new Error('Unsupported URL');
          ed.chain().focus().insertContent({ type: 'image', attrs: { src: url.href } }).run();
        } catch { toast.error('Enter a valid http or https image URL.'); }
      });
      return;
    }
    item.run(ed);
  }, [prompt]);

  // Keeps the palette's query in step with the document. Two modes: a "+"-opened palette tracks
  // everything typed inside the paragraph it created; otherwise the trigger is a literal "/" before
  // the caret. Defined before useEditor so onUpdate/onSelectionUpdate close over a stable reference.
  const recomputeSlash = useCallback((ed: Editor) => {
    if (!ed.isEditable) { setSlash(null); return; }
    // GFM cells only support inline text. Offering block conversions here would
    // silently fail the table schema's single-paragraph constraint.
    if (isInTable(ed.state)) { setSlash(null); return; }
    const { state } = ed;
    const { from, empty } = state.selection;
    const prev = slashRef.current;

    if (prev?.forced) {
      const $f = state.selection.$from;
      // Leaving the seeded block (click elsewhere, arrow out, select a range) closes the palette.
      if (!empty || from < prev.from || $f.start() !== prev.from) { closeSlash(); return; }
      const query = state.doc.textBetween(prev.from, from, ' ', ' ');
      setSlash((p) => (p ? { ...p, to: from, query, index: p.query === query ? p.index : 0 } : p));
      return;
    }

    if (!empty) { setSlash(null); return; }
    const $from = state.selection.$from;
    const textBefore = $from.parent.textBetween(0, $from.parentOffset, undefined, ' ');
    const m = textBefore.match(/(?:^|\s)\/([^\s/]*)$/);
    if (!m || $from.parent.type.name === 'codeBlock') {
      if (prev) setSlash(null);
      return;
    }
    const slashFrom = from - m[1].length - 1;
    let coords;
    try { coords = ed.view.coordsAtPos(slashFrom); } catch { setSlash(null); return; }
    const wrapRect = wrapRef.current?.getBoundingClientRect();
    setSlash((p) => ({
      from: slashFrom,
      to: from,
      query: m[1],
      index: p && p.query === m[1] ? p.index : 0,
      left: coords.left - (wrapRect?.left ?? 0),
      top: coords.bottom - (wrapRect?.top ?? 0) + 4,
    }));
  }, [closeSlash]);

  const editor = useEditor({
    extensions: [
      StarterKit.configure({
        codeBlock: { HTMLAttributes: { class: 'doc-code' } },
        // A visible drop line while dragging a block by its grip.
        dropcursor: { color: 'hsl(var(--primary))', width: 2 },
        // Live: the shared document has its own undo, which only undoes YOUR changes.
        ...(live ? { history: false as const } : {}),
      }),
      ...(live ? [
        Collaboration.configure({ document: live.ydoc }),
        CollaborationCursor.configure({ provider: live.provider, user: live.user, render: renderCaret }),
      ] : []),
      Markdown.configure({ html: false, linkify: true, breaks: false, transformPastedText: true, transformCopiedText: true }),
      Placeholder,
      RawAngleBrackets,
      HeadingOutlineIds,
      CommentHighlights,
      InlineSlot,
      Link,
      DocImage,
      Callout,
      Mermaid.configure({ onEdit: (req) => requestMermaidEditRef.current(req) }),
      ...visualBlockExtensions((req) => requestVisualEditRef.current(req)),
      ...TABLE_EXTENSIONS,
      ...TASK_EXTENSIONS,
    ],
    // Live: the shared document is the content (filled from `value` once, below, if it's brand new).
    content: live ? undefined : (value || ''),
    editable,
    autofocus: autofocus ? 'end' : false,
    immediatelyRender: false,
    editorProps: {
      attributes: { class: 'doc-editor focus:outline-none' },
      handleKeyDown: (_view, event) => {
        const s = slashRef.current;
        if (!s) return false;
        if (event.key === 'Escape') {
          event.preventDefault();
          closeSlash();
          return true;
        }
        // Nothing matches the query — the palette is showing its empty state, so it has no claim on
        // the keyboard. Writing "Config lives in /etc" opens an empty palette; swallowing Enter and
        // the arrows there would leave the caret stuck with no visible reason why.
        const items = filterCommands(s.query);
        if (!items.length) return false;
        if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
          event.preventDefault();
          setSlash((prev) => (prev ? { ...prev, index: wrap(prev.index + (event.key === 'ArrowDown' ? 1 : -1), items.length) } : prev));
          return true;
        }
        if (event.key === 'Enter') {
          event.preventDefault();
          const item = items[Math.min(s.index, items.length - 1)];
          if (item) applyCommand(item);
          return true;
        }
        return false;
      },
    },
    onUpdate: ({ editor, transaction }) => {
      const md = editor.storage.markdown.getMarkdown();
      lastEmitted.current = md;
      onChange?.(md);
      recomputeSlash(editor);
      // Live: tell the others "<name> is typing…" for a moment after OUR edits (not ones that arrived).
      const lv = liveRef.current;
      // Anything the shared-document layer dispatched (loading, others' edits) carries its meta; typing doesn't.
      const fromSync = transaction.getMeta('y-sync$') != null;
      if (lv && !fromSync && transaction.docChanged) {
        if (!typingRef.current) { typingRef.current = true; editor.commands.updateUser({ ...lv.user, typing: true }); }
        if (typingTimer.current) clearTimeout(typingTimer.current);
        typingTimer.current = setTimeout(() => {
          typingRef.current = false;
          if (!editor.isDestroyed) editor.commands.updateUser({ ...lv.user, typing: false });
        }, 1500);
      }
    },
    onSelectionUpdate: ({ editor }) => recomputeSlash(editor),
  });
  editorRef.current = editor;
  useEffect(() => { editor?.setEditable(editable); }, [editor, editable]);

  // External value → editor (e.g. discarding edits / a revision restore). Our own keystrokes are
  // skipped so the cursor isn't reset on every change.
  //
  // setContent is deferred to a microtask rather than run inline: parsing markdown that contains a
  // diagram re-mounts the Mermaid React node view, which TipTap mounts through its ReactRenderer
  // with flushSync. Called straight from this effect that flushSync lands inside React's passive-
  // effect commit, where it's illegal ("flushSync was called from inside a lifecycle method …").
  // A microtask runs once the commit has unwound, so the node views mount cleanly. `cancelled`
  // drops a pending apply that a newer value — or an unmount — has already superseded.
  useEffect(() => {
    if (!editor || live || value === lastEmitted.current) return;   // live: the shared document drives content
    lastEmitted.current = value;
    let cancelled = false;
    queueMicrotask(() => {
      if (cancelled || editor.isDestroyed) return;
      editor.commands.setContent(value || '', false);
    });
    return () => { cancelled = true; };
  }, [value, editor]);

  // Live: a brand-new shared document starts empty — the first person in fills it with the saved text,
  // exactly once (a flag in the shared document stops a second person filling it again).
  // Waits a moment first, so people who opened it at the same instant have appeared — then only one of
  // them (the leader) fills it.
  useEffect(() => {
    if (!editor || !live) return;
    const t = setTimeout(() => {
      if (editor.isDestroyed) return;
      const meta = live.ydoc.getMap<boolean>('docstride');
      const frag = live.ydoc.getXmlFragment('default');
      if (frag.length > 0 || meta.get('seeded')) {
        if (frag.length > 0 && !meta.get('seeded')) meta.set('seeded', true);
        return;
      }
      if (!live.isLeader() || !(value || '').trim()) return;
      meta.set('seeded', true);
      editor.commands.setContent(value || '', true);
    }, 500);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editor, live]);
  useEffect(() => () => { if (typingTimer.current) clearTimeout(typingTimer.current); }, []);
  useEffect(() => {
    if (!editor || !live || liveReset == null) return;
    queueMicrotask(() => {
      if (!editor.isDestroyed) editor.commands.setContent(liveReset, true);
      onLiveResetDone?.();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editor, live, liveReset]);

  // Live: margin markers — a small avatar in the left margin beside the paragraph each other person is in
  // (like Word), so you can see where people are working even when their cursor is off-screen.
  const [markers, setMarkers] = useState<MarginMarker[]>([]);
  useEffect(() => {
    if (!editor || !live) { setMarkers([]); return; }
    let raf = 0;
    const measure = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const wrap = wrapRef.current;
        if (!wrap) return;
        const wr = wrap.getBoundingClientRect();
        const byBlock = new Map<Element, MarginMarker>();
        // Who's typing right now (the editor re-uses a cursor's drawn label, so keep its text current here).
        const typingIds = new Set<string>();
        live.provider.awareness?.getStates().forEach((st) => {
          const u = (st as { user?: LiveUser }).user;
          if (u?.typing && u.id) typingIds.add(u.id);
        });
        wrap.querySelectorAll<HTMLElement>('.collaboration-cursor__caret').forEach((caret) => {
          const labelEl = caret.querySelector('.collaboration-cursor__label');
          const name = (labelEl?.textContent ?? '').replace(/ is typing…$/, '');
          const want = typingIds.has(caret.dataset.userId || '') ? `${name} is typing…` : name;
          if (labelEl && labelEl.textContent !== want) labelEl.textContent = want;
          const block = caret.closest('.ProseMirror > *');
          if (!block) return;
          const m = byBlock.get(block) ?? { top: block.getBoundingClientRect().top - wr.top, people: [] };
          if (!m.people.some((p) => p.id === caret.dataset.userId)) {
            m.people.push({ id: caret.dataset.userId || name, name, color: caret.style.borderColor });
          }
          byBlock.set(block, m);
        });
        const next = [...byBlock.values()];
        setMarkers((prev) => (JSON.stringify(prev) === JSON.stringify(next) ? prev : next));
      });
    };
    measure();
    editor.on('transaction', measure);
    live.provider.awareness?.on('change', measure);
    window.addEventListener('resize', measure);
    const t = setInterval(measure, 1500);   // catches layout shifts (images loading, comment boxes opening)
    return () => {
      cancelAnimationFrame(raf);
      editor.off('transaction', measure);
      live.provider.awareness?.off('change', measure);
      window.removeEventListener('resize', measure);
      clearInterval(t);
    };
  }, [editor, live]);

  // Paint the anchored comments as highlights, and keep them in sync as they load / change. A ref
  // signature skips redundant redraws when the parent re-renders with an equivalent list.
  const commentSigRef = useRef<string>('');
  useEffect(() => {
    if (!editor) return;
    const list = comments ?? [];
    const sig = list.map((c) => `${c.id}:${c.resolved ? 1 : 0}:${c.anchor_text}`).join('|');
    if (sig === commentSigRef.current) return;
    commentSigRef.current = sig;
    setCommentHighlights(editor, list);
  }, [editor, comments]);

  // Click a comment highlight → hand its thread id + the highlight's screen rect to the parent (so it
  // can pop the thread open right there and reveal it in the Comments rail). The click still falls
  // through to place the caret, so highlighted text stays editable.
  const onWrapClick = useCallback((e: ReactMouseEvent<HTMLDivElement>) => {
    if (!onCommentClick) return;
    const el = (e.target as HTMLElement | null)?.closest?.('[data-thread]') as HTMLElement | null;
    const id = el?.getAttribute('data-thread');
    if (el && id) onCommentClick(id, el.getBoundingClientRect());
  }, [onCommentClick]);

  useEffect(() => {
    editor?.setEditable(editable);
  }, [editor, editable]);

  // Click anywhere outside the palette dismisses it (and cleans up "+" scaffolding).
  useEffect(() => {
    if (!slash) return;
    const onDown = (e: MouseEvent) => {
      if ((e.target as HTMLElement)?.closest?.('.doc-slash')) return;
      closeSlash();
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  }, [slash, closeSlash]);

  // — block handle: follow the pointer's block; keep it while hovering the gutter/handle —
  const onMouseMove = useCallback((e: React.MouseEvent) => {
    if (!editor || !editor.isEditable || draggingRef.current) return;
    if ((e.target as HTMLElement).closest('[data-doc-handle]')) return; // don't recompute over the handle
    const posInfo = editor.view.posAtCoords({ left: e.clientX, top: e.clientY });
    // Fall back to a point pulled to the right into the text column when hovering the left gutter.
    const info = posInfo ?? editor.view.posAtCoords({ left: (wrapRef.current?.getBoundingClientRect().left ?? 0) + 60, top: e.clientY });
    if (!info) return;
    const block = topBlockRangeAt(editor, info.pos);
    if (!block) return;
    try {
      const dom = editor.view.nodeDOM(block.from) as HTMLElement | null;
      const rect = (dom && dom.getBoundingClientRect) ? dom.getBoundingClientRect() : editor.view.coordsAtPos(block.from + 1);
      const wrapRect = wrapRef.current!.getBoundingClientRect();
      const rectTop = ('top' in rect ? rect.top : (rect as DOMRect).top);
      // Sit the handle on the block's FIRST LINE, not its whole box: read the line-height so "+"/grip
      // centre on the text, and push past any top padding/border (callouts, quotes, headings each
      // differ) so they never float above a tall heading or a padded callout's border.
      let lineH = 24, offTop = 0;
      if (dom && typeof getComputedStyle === 'function') {
        const cs = getComputedStyle(dom);
        const lh = parseFloat(cs.lineHeight);
        lineH = Number.isFinite(lh) ? lh : (parseFloat(cs.fontSize) || 15) * 1.5;
        offTop = (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.borderTopWidth) || 0);
      }
      const top = rectTop - wrapRect.top + offTop;
      setHandle({ top, lineH, block, dom });
    } catch { /* ignore transient geometry errors */ }

    // The comment button follows the LINE under the pointer (a paragraph, heading or list item) —
    // finer than the block handle above, which is per top-level block (a whole list).
    if (lineHideTimer.current) { clearTimeout(lineHideTimer.current); lineHideTimer.current = null; }
    if (!onAddComment || !canComment || commentBox) { setLineHover(null); return; }
    try {
      const line = lineAt(editor, info.pos);
      const ldom = line ? (editor.view.nodeDOM(line.start) as HTMLElement | null) : null;
      if (!line || !ldom || !ldom.getBoundingClientRect) { setLineHover(null); return; }
      const wrapRect = wrapRef.current!.getBoundingClientRect();
      const r = ldom.getBoundingClientRect();
      const cs = getComputedStyle(ldom);
      const lh = parseFloat(cs.lineHeight);
      const lineH = Number.isFinite(lh) ? lh : (parseFloat(cs.fontSize) || 15) * 1.5;
      const top = r.top - wrapRect.top + (parseFloat(cs.paddingTop) || 0);
      const bottom = r.bottom - wrapRect.top;
      setLineHover((cur) => (cur && cur.text === line.text && Math.abs(cur.top - top) < 1 ? cur : { top, lineH, bottom, text: line.text, start: line.start }));
    } catch { setLineHover(null); }
  }, [editor, onAddComment, canComment, commentBox]);

  // Open the comment box under a line, or under the end of the current selection.
  // The box opens INSIDE the document right after the line (GitHub-style), pushing what follows down.
  const openCommentUnderLine = useCallback((line: NonNullable<typeof lineHover>) => {
    if (!editor) return;
    const pos = afterLine(editor, line.start + 1);
    if (pos == null) return;
    setCommentBox({ pos, quote: line.text });
    setLineHover(null);
    setHandle(null);
  }, [editor]);
  const openCommentForSelection = useCallback((quote: string) => {
    if (!editor) return;
    const pos = afterLine(editor, editor.state.selection.to);
    if (pos == null) return;
    setCommentBox({ pos, quote });
    setLineHover(null);
    setHandle(null);
  }, [editor]);

  // Where the open thread sits: just after the line holding its first highlight.
  const [threadPos, setThreadPos] = useState<number | null>(null);
  useEffect(() => {
    if (!editor || !inlineThread) { setThreadPos(null); return; }
    const mark = editor.view.dom.querySelector(`[data-thread="${CSS.escape(inlineThread.id)}"]`);
    if (!mark) { setThreadPos(null); return; }
    try { setThreadPos(afterLine(editor, editor.view.posAtDOM(mark, 0))); } catch { setThreadPos(null); }
  }, [editor, inlineThread?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  // One slot in the document: the new-comment box wins over an open thread.
  const slotPos = commentBox ? commentBox.pos : (inlineThread ? threadPos : null);
  useEffect(() => { if (editor) setInlineSlot(editor, slotPos); }, [editor, slotPos]);
  useEffect(() => () => { if (editor && !editor.isDestroyed) setInlineSlot(editor, null); }, [editor]);
  const slotEl = slotPos != null ? inlineSlotElement(editor) : null;
  const postComment = async (body: string, attachmentIds: string[]) => {
    if (!commentBox || !onAddComment) return;
    const ok = await onAddComment(commentBox.quote, body, attachmentIds);
    if (ok !== false) setCommentBox(null);    // a failed post keeps the box (and the draft) open
  };

  // The live range of the hovered block, recomputed from its DOM node (positions may have shifted
  // since the hover — e.g. dismissing a "+" palette removes a paragraph above it).
  const liveRange = useCallback((h: NonNullable<HandleState>): BlockRange => {
    if (editor && h.dom && h.dom.isConnected) {
      try {
        const fresh = topBlockRangeAt(editor, editor.view.posAtDOM(h.dom, 0));
        if (fresh) return fresh;
      } catch { /* fall through to the cached range */ }
    }
    return h.block;
  }, [editor]);

  const openBlockMenuFor = useCallback((block: BlockRange, anchorEl: HTMLElement) => {
    // Put the caret in the block the grip belongs to BEFORE opening the menu. The grip sits outside
    // view.dom, so clicking it doesn't move the selection — and the menu's table actions read the
    // live selection, so without this "Delete table" on table B would delete table A just because
    // the caret was parked there.
    if (editor) {
      try {
        const { state } = editor;
        const pos = Math.min(block.from + 1, state.doc.content.size);
        editor.view.dispatch(state.tr.setSelection(TextSelection.near(state.doc.resolve(pos))));
      } catch { /* leave the selection alone if the position won't resolve */ }
    }
    const wrapRect = wrapRef.current!.getBoundingClientRect();
    const r = anchorEl.getBoundingClientRect();
    setBlockMenu({ top: r.bottom - wrapRect.top + 4, left: r.left - wrapRect.left, block });
  }, [editor]);

  // "+" → add a block BELOW this one and ask what it should be. It opens the palette directly in
  // `forced` mode against a new empty paragraph — no "/" is written into the document, so there is
  // never a stray character to clean up, and anything typed just filters the list. Picking a
  // command turns the paragraph into that block; dismissing removes it again if it's still empty.
  const addBlockAfter = useCallback((block: BlockRange) => {
    if (!editor) return;
    const para = block.to;          // where the new paragraph node starts
    const inside = para + 1;        // …and where its (empty) content begins
    editor.chain().focus().insertContentAt(para, { type: 'paragraph' }).setTextSelection(inside).run();
    let left = 0;
    let top = 0;
    try {
      const coords = editor.view.coordsAtPos(inside);
      const wrapRect = wrapRef.current?.getBoundingClientRect();
      left = coords.left - (wrapRect?.left ?? 0);
      top = coords.bottom - (wrapRect?.top ?? 0) + 4;
    } catch { /* fall back to the wrapper origin */ }
    // After .run(), so this lands on top of the recomputeSlash(null) that the insert triggered.
    setSlash({ from: inside, to: inside, query: '', index: 0, left, top, forced: true, para });
    setHandle(null);
  }, [editor]);

  // Grip → drag the whole block to a new position. The handle lives outside `view.dom`, so
  // ProseMirror's own dragstart never fires for it; we populate `view.dragging` by hand and let
  // PM's drop pipeline (plus the Dropcursor) do the rest. `node` is the undocumented third field —
  // without it PM falls back to `tr.deleteSelection()` and can delete the wrong block.
  const onHandleDragStart = useCallback((e: React.DragEvent, block: BlockRange) => {
    if (!editor) return;
    const view = editor.view;
    let sel: NodeSelection;
    try {
      sel = NodeSelection.create(view.state.doc, block.from);
    } catch {
      e.preventDefault();
      return;
    }
    view.dispatch(view.state.tr.setSelection(sel));
    const slice = sel.content();
    try {
      const { dom, text } = view.serializeForClipboard(slice);
      e.dataTransfer.clearData();
      e.dataTransfer.setData('text/html', dom.innerHTML);
      e.dataTransfer.setData('text/plain', text);
    } catch {
      // Firefox/Safari abort a drag with an empty DataTransfer — always leave something on it.
      e.dataTransfer.setData('text/plain', ' ');
    }
    e.dataTransfer.effectAllowed = 'copyMove';
    const nodeDom = view.nodeDOM(block.from) as HTMLElement | null;
    if (nodeDom?.getBoundingClientRect) e.dataTransfer.setDragImage(nodeDom, 0, 0);
    draggingRef.current = true;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    (view as any).dragging = { slice, move: true, node: sel };
    setBlockMenu(null);
  }, [editor]);

  const onHandleDragEnd = useCallback(() => {
    draggingRef.current = false;
    // ProseMirror clears `view.dragging` from a dragend handler bound to view.dom; our handle sits
    // OUTSIDE the editor, so that never fires and a cancelled drag would leave the slice armed for
    // the next unrelated drop. Clear it ourselves (drop has already run by now if there was one).
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    if (editor) (editor.view as any).dragging = null;
    setHandle(null);          // the cached [from,to] is stale after a move
    setBlockMenu(null);
  }, [editor]);

  if (!editor) return null;

  return (
    <div ref={wrapRef} className={cn('doc-editor-wrap relative', className)} onMouseMove={onMouseMove}
      onClick={onWrapClick}
      onMouseLeave={() => {
        if (draggingRef.current) return;
        setHandle(null);
        // The comment button sits in the gutter, a little left of the text — give the pointer a moment
        // to get to it before it goes away.
        if (lineHideTimer.current) clearTimeout(lineHideTimer.current);
        lineHideTimer.current = setTimeout(() => setLineHover(null), 300);
      }}>
      <EditorStyles />

      {/* Selection bubble menu — format + turn-into + link + comment/chat */}
      <BubbleMenu editor={editor} tippyOptions={{ duration: 120, maxWidth: 'none' }}
        shouldShow={({ editor, from, to }) => editable && from !== to && !editor.isActive('codeBlock') && !editor.isActive('image') && !editor.isActive('mermaid') && !listBlocks().some((b) => editor.isActive(nodeNameFor(b.kind)))}>
        <SelectionMenu
          editor={editor}
          onAddToChat={onAddToChat} onAddComment={onAddComment} canComment={canComment}
          onOpenComment={openCommentForSelection}
        />
      </BubbleMenu>

      {/* Live: where the others are — one avatar per person, beside their paragraph, under the hover buttons. */}
      {markers.map((m) => (
        <div key={`${m.top}:${m.people.map((p) => p.id).join(',')}`} className="doc-live-marker" style={{ top: m.top }}
          title={m.people.map((p) => p.name).join(', ')} aria-hidden>
          {m.people.slice(0, 3).map((p, i) => (
            <span key={p.id} className="doc-live-marker-avatar" style={{ background: p.color, marginLeft: i ? -6 : 0 }}>{initialsOf(p.name)}</span>
          ))}
        </div>
      ))}

      {/* Comment button for the line under the pointer — left of the block handle */}
      {editable && onAddComment && canComment && lineHover && !commentBox && (
        <div data-doc-handle className="doc-handle" style={{ top: lineHover.top, height: lineHover.lineH, left: -59, width: 22, paddingRight: 0 }}
          onMouseEnter={() => { if (lineHideTimer.current) { clearTimeout(lineHideTimer.current); lineHideTimer.current = null; } }}>
          <button type="button" title="Comment on this line" aria-label="Comment on this line"
            className="doc-handle-btn doc-handle-comment" onClick={() => openCommentUnderLine(lineHover)}>
            <MessageSquarePlus aria-hidden className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* The comment box — or an open thread — inside the document, right under its line. */}
      {slotEl && createPortal(
        <div className="doc-inline-box" onMouseMove={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
          {commentBox
            ? <CommentComposer slug={slug} uploadPath={commentUploadPath} quote={commentBox.quote}
                onCancel={() => setCommentBox(null)} onSubmit={postComment} />
            : inlineThread?.node}
        </div>,
        slotEl,
      )}

      {/* Left-gutter block handle (appears on hover) */}
      {editable && handle && (
        <div data-doc-handle className="doc-handle" style={{ top: handle.top, height: handle.lineH }}>
          <button type="button" title="Add a block below" aria-label="Add a block below" className="doc-handle-btn"
            onClick={() => addBlockAfter(liveRange(handle))}>
            <Plus className="h-3.5 w-3.5" />
          </button>
          <button type="button" title="Drag to move · click for block actions" aria-label="Block actions"
            className="doc-handle-btn doc-handle-grip" draggable
            onDragStart={(e) => onHandleDragStart(e, liveRange(handle))}
            onDragEnd={onHandleDragEnd}
            onClick={(e) => openBlockMenuFor(liveRange(handle), e.currentTarget)}>
            <GripVertical className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      {/* Block actions menu (from the grip) */}
      {blockMenu && (
        <>
          <div className="fixed inset-0 z-40" onMouseDown={() => setBlockMenu(null)} />
          <BlockMenu editor={editor} state={blockMenu} onClose={() => setBlockMenu(null)} />
        </>
      )}

      {/* Block palette — "/" inline, or the gutter "+" */}
      {slash && (
        <SlashMenu state={slash} onPick={applyCommand} onHover={(i) => setSlash((p) => (p ? { ...p, index: i } : p))} />
      )}

      {/* Mermaid diagram editor — opened from a diagram block's Edit button */}
      <MermaidEditorDialog state={mermaidDialog} onClose={() => setMermaidDialog(null)} />
      <VisualBlockDialog state={visualDialog} onClose={() => setVisualDialog(null)} />
      {imageDialog}

      <EditorContent editor={editor} />
    </div>
  );
}

// ── selection bubble menu ─────────────────────────────────────────────────────
function SelectionMenu({ editor, onAddToChat, onAddComment, canComment, onOpenComment }: {
  editor: Editor;
  onAddToChat?: (quote: string) => void;
  onAddComment?: RichDocumentEditorProps['onAddComment'];
  canComment?: boolean;
  /** Open the comment box for the current selection (it lives outside this bubble). */
  onOpenComment: (quote: string) => void;
}) {
  const [linkOpen, setLinkOpen] = useState(false);
  const [href, setHref] = useState('');

  const { from, to } = editor.state.selection;
  const quote = editor.state.doc.textBetween(from, to, '\n', ' ').trim();
  // A comment anchors by matching its text against the document's text blocks — the SAME match the
  // highlight layer (CommentHighlights) makes. Offer the action when every non-trivial line of the
  // selection is found in the document's plain text, so a MULTI-LINE selection (a run of list items
  // or paragraphs) is commentable too — not just a single unformatted run. Whitespace is collapsed
  // so blank-line / indentation differences between the selection and the source don't block it.
  const collapse = (s: string) => s.replace(/\s+/g, ' ').trim();
  const docText = collapse(editor.state.doc.textBetween(0, editor.state.doc.content.size, '\n', ' '));
  const quoteLines = quote.split('\n').map(collapse).filter((l) => l.length > 0);
  const anchorable = quoteLines.length > 0 && quoteLines.every((l) => docText.includes(l));

  const applyLink = () => {
    const url = href.trim();
    if (url) editor.chain().focus().extendMarkRange('link').setMark('link', { href: normalizeUrl(url) }).run();
    else editor.chain().focus().extendMarkRange('link').unsetMark('link').run();
    setLinkOpen(false);
    setHref('');
  };

  if (linkOpen) {
    return (
      <div className="doc-bubble" onMouseDown={(e) => e.preventDefault()}>
        <input autoFocus value={href} onChange={(e) => setHref(e.target.value)} placeholder="Paste a link…"
          className="h-7 w-52 rounded-md border border-border bg-background px-2 text-[12.5px] outline-none focus:border-primary"
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); applyLink(); } if (e.key === 'Escape') setLinkOpen(false); }} />
        <button type="button" className="doc-bubble-btn" onMouseDown={(e) => { e.preventDefault(); applyLink(); }}>Apply</button>
      </div>
    );
  }

  return (
    <div className="doc-bubble" onMouseDown={(e) => e.preventDefault()}>
      <BubbleBtn active={editor.isActive('bold')} onClick={() => editor.chain().focus().toggleBold().run()} title="Bold"><Bold className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('italic')} onClick={() => editor.chain().focus().toggleItalic().run()} title="Italic"><Italic className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('strike')} onClick={() => editor.chain().focus().toggleStrike().run()} title="Strikethrough"><Strikethrough className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('code')} onClick={() => editor.chain().focus().toggleCode().run()} title="Inline code"><CodeIcon className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('link')} onClick={() => { setHref(editor.getAttributes('link').href || ''); setLinkOpen(true); }} title="Link"><LinkIcon className="h-3.5 w-3.5" /></BubbleBtn>
      <span className="doc-bubble-sep" />
      <BubbleBtn active={editor.isActive('heading', { level: 1 })} onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()} title="Heading 1"><Heading1 className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('heading', { level: 2 })} onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()} title="Heading 2"><Heading2 className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('bulletList')} onClick={() => editor.chain().focus().toggleBulletList().run()} title="Bulleted list"><List className="h-3.5 w-3.5" /></BubbleBtn>
      <BubbleBtn active={editor.isActive('blockquote')} onClick={() => editor.chain().focus().toggleBlockquote().run()} title="Quote"><Quote className="h-3.5 w-3.5" /></BubbleBtn>

      {/* Collaboration — the two actions the read surface offers, kept available while editing. */}
      {(onAddComment && canComment) || onAddToChat ? <span className="doc-bubble-sep" /> : null}
      {onAddComment && canComment && (
        <BubbleBtn
          onClick={() => { if (anchorable) onOpenComment(quote); }}
          disabled={!anchorable}
          title={anchorable
            ? 'Add a comment on this selection'
            : 'This selection can’t be anchored — it crosses formatted text or a block edge. Try selecting plain text.'}
        >
          <MessageSquarePlus className="h-3.5 w-3.5" /> <span className="ml-1">Comment</span>
        </BubbleBtn>
      )}
      {onAddToChat && (
        <BubbleBtn onClick={() => { if (quote) onAddToChat(quote); }} title="Send this selection to the AI assistant">
          <Sparkles className="h-3.5 w-3.5" /> <span className="ml-1">Add to chat</span>
        </BubbleBtn>
      )}
    </div>
  );
}

function BubbleBtn({ active, onClick, title, disabled, children }: {
  active?: boolean; onClick: () => void; title: string; disabled?: boolean; children: React.ReactNode;
}) {
  return (
    <button type="button" title={title} aria-label={title} aria-pressed={active} disabled={disabled}
      className={cn('doc-bubble-btn', active && 'is-active', disabled && 'is-disabled')}
      onMouseDown={(e) => { e.preventDefault(); if (!disabled) onClick(); }}>
      {children}
    </button>
  );
}

// ── slash menu ─────────────────────────────────────────────────────────────────
function filterCommands(query: string): Cmd[] {
  const q = query.trim().toLowerCase();
  if (!q) return COMMANDS;
  return COMMANDS.filter((c) => (c.title + ' ' + c.keywords).toLowerCase().includes(q));
}

function SlashMenu({ state, onPick, onHover }: {
  state: NonNullable<SlashState>; onPick: (c: Cmd) => void; onHover: (i: number) => void;
}) {
  const items = filterCommands(state.query);
  const listRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-idx="${state.index}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [state.index]);
  if (!items.length) {
    return <div className="doc-slash" style={{ left: state.left, top: state.top }}><div className="doc-slash-empty">No blocks match “{state.query}”</div></div>;
  }
  return (
    <div className="doc-slash" style={{ left: state.left, top: state.top }} ref={listRef} onMouseDown={(e) => e.preventDefault()}>
      {items.map((c, i) => {
        const Icon = c.icon;
        return (
          <button key={c.id} data-idx={i} type="button" onMouseEnter={() => onHover(i)} onClick={() => onPick(c)}
            className={cn('doc-slash-item', i === state.index && 'is-active')}>
            <span className="doc-slash-icon"><Icon className="h-4 w-4" /></span>
            <span className="min-w-0">
              <span className="doc-slash-title">{c.title}</span>
              <span className="doc-slash-hint">{c.hint}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

// ── block actions menu ──────────────────────────────────────────────────────────
function BlockMenu({ editor, state, onClose }: { editor: Editor; state: { top: number; left: number; block: BlockRange }; onClose: () => void }) {
  const [turnInto, setTurnInto] = useState(false);
  const [tableOpen, setTableOpen] = useState(false);
  const { block } = state;
  const inTable = isInTable(editor.state);
  const turnIntoItems = useMemo(() => COMMANDS.filter((c) => c.turnInto), []);

  const selectBlock = () => editor.chain().focus().setTextSelection({ from: block.from + 1, to: Math.max(block.from + 1, block.to - 1) });

  const duplicate = () => {
    try {
      const node = editor.state.doc.child(indexOfBlock(editor, block.from));
      editor.chain().focus().insertContentAt(block.to, node.toJSON()).run();
    } catch { /* ignore */ }
    onClose();
  };
  const del = () => { editor.chain().focus().deleteRange({ from: block.from, to: block.to }).run(); onClose(); };
  const move = (dir: -1 | 1) => { moveTopBlock(editor, block, dir); onClose(); };
  const turn = (cmd: Cmd) => { selectBlock().run(); cmd.run(editor); onClose(); };
  const runTable = (fn: (typeof TABLE_ACTIONS)[number]['run']) => {
    fn(editor.state, editor.view.dispatch);
    editor.view.focus();
    onClose();
  };

  return (
    <div className="doc-blockmenu" style={{ top: state.top, left: state.left }} onMouseDown={(e) => e.stopPropagation()}>
      <div className="doc-blockmenu-rel" onMouseLeave={() => setTurnInto(false)}>
        <button type="button" className="doc-blockmenu-item" onMouseEnter={() => { setTurnInto(true); setTableOpen(false); }}>
          <TypeIcon className="h-3.5 w-3.5" /> Turn into <ChevronRight className="ml-auto h-3.5 w-3.5 opacity-60" />
        </button>
        {turnInto && (
          <div className="doc-blockmenu doc-blockmenu-sub">
            {turnIntoItems.map((c) => {
              const Icon = c.icon;
              return (
                <button key={c.id} type="button" className="doc-blockmenu-item" onClick={() => turn(c)}>
                  <Icon className="h-3.5 w-3.5" /> {c.title}
                </button>
              );
            })}
            <button type="button" className="doc-blockmenu-item" onClick={() => { selectBlock().run(); editor.chain().focus().wrapIn('callout', { type: 'note' }).run(); onClose(); }}>
              <Info className="h-3.5 w-3.5" /> Callout
            </button>
          </div>
        )}
      </div>

      {/* Table row/column actions, only when the cursor is actually inside a table. */}
      {inTable && (
        <div className="doc-blockmenu-rel" onMouseLeave={() => setTableOpen(false)}>
          <button type="button" className="doc-blockmenu-item" onMouseEnter={() => { setTableOpen(true); setTurnInto(false); }}>
            <Grid3x3 className="h-3.5 w-3.5" /> Table <ChevronRight className="ml-auto h-3.5 w-3.5 opacity-60" />
          </button>
          {tableOpen && (
            <div className="doc-blockmenu doc-blockmenu-sub">
              {TABLE_ACTIONS.map((a) => (
                <button key={a.id} type="button"
                  className={cn('doc-blockmenu-item', 'danger' in a && a.danger && 'is-danger')}
                  onClick={() => runTable(a.run)}>
                  {a.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <button type="button" className="doc-blockmenu-item" onClick={duplicate}><Copy className="h-3.5 w-3.5" /> Duplicate</button>
      <button type="button" className="doc-blockmenu-item" onClick={() => move(-1)}><ArrowUp className="h-3.5 w-3.5" /> Move up</button>
      <button type="button" className="doc-blockmenu-item" onClick={() => move(1)}><ArrowDown className="h-3.5 w-3.5" /> Move down</button>
      <span className="doc-blockmenu-sep" />
      <button type="button" className="doc-blockmenu-item is-danger" onClick={del}><Trash2 className="h-3.5 w-3.5" /> Delete</button>
    </div>
  );
}

function indexOfBlock(editor: Editor, from: number): number {
  let offset = 0;
  const doc = editor.state.doc;
  for (let i = 0; i < doc.childCount; i++) {
    if (offset === from) return i;
    offset += doc.child(i).nodeSize;
  }
  return 0;
}

function moveTopBlock(editor: Editor, block: BlockRange, dir: -1 | 1) {
  try {
    const doc = editor.state.doc;
    const index = indexOfBlock(editor, block.from);
    const j = index + dir;
    if (j < 0 || j >= doc.childCount) return;
    const node = doc.child(index);
    const sibFrom = (() => { let o = 0; for (let i = 0; i < j; i++) o += doc.child(i).nodeSize; return o; })();
    const sibTo = sibFrom + doc.child(j).nodeSize;
    let tr = editor.state.tr.delete(block.from, block.to);
    const insertAt = dir > 0 ? sibTo - node.nodeSize : sibFrom;
    tr = tr.insert(insertAt, node);
    editor.view.dispatch(tr.scrollIntoView());
  } catch { /* ignore */ }
}

// ── small utilities ────────────────────────────────────────────────────────────
function wrap(i: number, n: number): number { return ((i % n) + n) % n; }
function normalizeUrl(url: string): string {
  if (/^(https?:|mailto:|\/|#)/i.test(url)) return url;
  return `https://${url}`;
}
