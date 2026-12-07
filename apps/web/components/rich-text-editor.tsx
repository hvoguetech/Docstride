'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useEditor, EditorContent, Mark, mergeAttributes, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { Markdown } from 'tiptap-markdown';
import Collaboration from '@tiptap/extension-collaboration';
import CollaborationCursor from '@tiptap/extension-collaboration-cursor';
import type * as Y from 'yjs';
import type { HocuspocusProvider } from '@hocuspocus/provider';
import {
  Bold,
  Italic,
  Strikethrough,
  Heading1,
  Heading2,
  Heading3,
  List,
  ListOrdered,
  Code,
  Quote,
  Undo,
  Redo,
  CircleDot,
  CheckCircle2,
  FileText,
  ListChecks,
  Image as ImageIcon,
  Paperclip,
  Lightbulb,
  ChevronsUpDown,
  Code2,
  Table as TableIcon,
  Minus,
  CalendarDays,
  Workflow,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { apiFetch } from '@/lib/use-api';
import { Details, Callout, DocImage } from '@/components/documents/editor/extensions';
import { TABLE_EXTENSIONS, TASK_EXTENSIONS, insertTable, isInTable } from '@/components/documents/editor/table-extensions';
import { Mermaid, insertMermaid, type MermaidEditRequest } from '@/components/documents/editor/mermaid-extension';
import { MermaidEditorDialog, type MermaidDialogState } from '@/components/documents/mermaid-editor-dialog';
import { DEFAULT_MERMAID_SOURCE } from '@/lib/mermaid';
import { authedSrc, isApiImage } from '@/lib/authed-image';
import { splitBlock } from '@tiptap/pm/commands';
import type { EditorState } from '@tiptap/pm/state';

// Images in issue text are stored as the API's attachment path, which needs the token; this node view shows
// them from a fetched copy while the document keeps the path. ignoreMutation: the swapped src never flows
// back into the document.
const InlineImage = DocImage.extend({
  addNodeView() {
    return ({ node }) => {
      const img = document.createElement('img');
      img.className = 'doc-img';
      const show = (src: string | null, alt: string | null) => {
        img.alt = alt ?? '';
        if (!src) { img.removeAttribute('src'); return; }
        if (!isApiImage(src)) { img.src = src; return; }
        img.removeAttribute('src');
        authedSrc(src).then((u) => { if (u && img.isConnected !== false) img.src = u; });
      };
      show(node.attrs.src, node.attrs.alt);
      return {
        dom: img,
        ignoreMutation: () => true,
        update: (n) => {
          if (n.type.name !== 'image') return false;
          show(n.attrs.src, n.attrs.alt);
          return true;
        },
      };
    };
  },
});

// Links (StarterKit has none, so a markdown link used to lose its URL in the editor). Named "link" so
// tiptap-markdown writes it back as [text](href). Used by @-references to issues and docs.
const Link = Mark.create({
  name: 'link',
  inclusive: false,
  addAttributes() {
    return { href: { default: null } };
  },
  parseHTML() {
    return [{ tag: 'a[href]' }];
  },
  renderHTML({ HTMLAttributes }) {
    return ['a', mergeAttributes(HTMLAttributes, { class: 'text-primary underline underline-offset-2' }), 0];
  },
});

/** Where @-suggestions come from: a repository (people, issues, docs) or a workspace (people). */
export type MentionScope = { owner?: string; repo?: string; slug?: string };

type RefItem = {
  type: 'user' | 'issue' | 'doc' | string;
  label: string;
  sublabel?: string | null;
  insert: string;
  href?: string | null;
};

const GROUP_LABEL: Record<string, string> = { user: 'Users', issue: 'Issues', doc: 'Docs' };
const TONES = ['bg-sky-600', 'bg-violet-600', 'bg-emerald-600', 'bg-rose-600', 'bg-amber-600', 'bg-teal-600', 'bg-indigo-600', 'bg-pink-600'];
const tone = (name: string) => TONES[[...name].reduce((a, c) => a + c.charCodeAt(0), 0) % TONES.length];

type MenuState = { from: number; to: number; query: string; left: number; top: number; above: boolean };

/** The "@query" right before the caret, if any (not after a word character, so emails don't trigger). */
function activeMention(state: EditorState): Omit<MenuState, 'left' | 'top' | 'above'> | null {
  const sel = state.selection;
  if (!sel.empty) return null;
  const $from = sel.$from;
  if ($from.parent.type.spec.code) return null;
  const before = $from.parent.textBetween(Math.max(0, $from.parentOffset - 60), $from.parentOffset, undefined, '\ufffc');
  const m = /(?:^|[^\w@])@([A-Za-z0-9._-]{0,40})$/.exec(before);
  if (!m) return null;
  const len = m[1].length + 1;
  return { from: $from.pos - len, to: $from.pos, query: m[1] };
}

/** Slash menu hooks the host provides: what "Attach files…" opens, and where "Insert media…" uploads to. */
export type BlockOptions = {
  onAttachFiles?: () => void;
  /** Uploads an image and resolves to its URL (null = failed; the host says why). */
  uploadImage?: (file: File) => Promise<string | null>;
};

type SlashCmd = {
  id: string;
  title: string;
  keywords: string;
  shortcut?: string;
  icon: React.ComponentType<{ className?: string }>;
  group: number;
  run: (editor: Editor, host: { pickImage: () => void; attach?: () => void; editDiagram: () => void }) => void;
};

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);
const MOD = isMac ? '⌘' : 'Ctrl ';
const ALT = isMac ? '⌥' : 'Alt ';
const SHIFT = isMac ? '⇧' : 'Shift ';

function toggleTaskList(editor: Editor) {
  if (editor.isActive('taskList')) { editor.chain().focus().liftListItem('taskItem').run(); return; }
  editor.chain().focus()
    .insertContent({ type: 'taskList', content: [{ type: 'taskItem', attrs: { checked: false }, content: [{ type: 'paragraph' }] }] })
    .run();
}

const SLASH_COMMANDS: SlashCmd[] = [
  { id: 'h1', title: 'Heading 1', keywords: 'h1 title heading big', shortcut: `${MOD}${ALT}1`, icon: Heading1, group: 0,
    run: (e) => e.chain().focus().setNode('heading', { level: 1 }).run() },
  { id: 'h2', title: 'Heading 2', keywords: 'h2 heading', shortcut: `${MOD}${ALT}2`, icon: Heading2, group: 0,
    run: (e) => e.chain().focus().setNode('heading', { level: 2 }).run() },
  { id: 'h3', title: 'Heading 3', keywords: 'h3 heading small', shortcut: `${MOD}${ALT}3`, icon: Heading3, group: 0,
    run: (e) => e.chain().focus().setNode('heading', { level: 3 }).run() },
  { id: 'ul', title: 'Bulleted list', keywords: 'bullet unordered list ul', shortcut: `${MOD}${SHIFT}8`, icon: List, group: 1,
    run: (e) => e.chain().focus().toggleBulletList().run() },
  { id: 'ol', title: 'Numbered list', keywords: 'numbered ordered list ol', shortcut: `${MOD}${SHIFT}7`, icon: ListOrdered, group: 1,
    run: (e) => e.chain().focus().toggleOrderedList().run() },
  { id: 'todo', title: 'Checklist', keywords: 'checklist todo task checkbox', icon: ListChecks, group: 1,
    run: (e) => toggleTaskList(e) },
  { id: 'media', title: 'Insert media…', keywords: 'image picture photo media upload screenshot', icon: ImageIcon, group: 2,
    run: (_e, h) => h.pickImage() },
  { id: 'attach', title: 'Attach files…', keywords: 'attach file upload attachment', icon: Paperclip, group: 2,
    run: (_e, h) => h.attach?.() },
  { id: 'quote', title: 'Blockquote', keywords: 'quote blockquote', shortcut: `${MOD}${SHIFT}B`, icon: Quote, group: 3,
    run: (e) => e.chain().focus().toggleBlockquote().run() },
  { id: 'callout', title: 'Callout', keywords: 'callout note tip warning admonition highlight', icon: Lightbulb, group: 3,
    run: (e) => e.chain().focus().insertContent({ type: 'callout', attrs: { type: 'note' }, content: [{ type: 'paragraph' }] }).run() },
  { id: 'details', title: 'Collapsible section', keywords: 'collapsible toggle details expand section', icon: ChevronsUpDown, group: 3,
    run: (e) => e.chain().focus().insertContent({
      type: 'details',
      content: [{ type: 'paragraph', content: [{ type: 'text', text: 'Section title' }] }, { type: 'paragraph' }],
    }).run() },
  { id: 'code', title: 'Code block', keywords: 'code snippet pre fenced', shortcut: `${MOD}${ALT}C`, icon: Code2, group: 3,
    run: (e) => e.chain().focus().toggleCodeBlock().run() },
  { id: 'table', title: 'Table', keywords: 'table grid rows columns', icon: TableIcon, group: 3,
    run: (e) => { insertTable(e, 3, 3); } },
  { id: 'hr', title: 'Divider', keywords: 'divider hr rule separator line', icon: Minus, group: 3,
    run: (e) => e.chain().focus().setHorizontalRule().run() },
  { id: 'date', title: 'Date', keywords: 'date today time now', icon: CalendarDays, group: 3,
    run: (e) => e.chain().focus().insertContent(
      new Date().toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) + ' ',
    ).run() },
  { id: 'diagram', title: 'Diagram', keywords: 'diagram mermaid flowchart sequence chart graph', icon: Workflow, group: 3,
    run: (_e, h) => h.editDiagram() },
];

/** The "/query" right before the caret: at the start of a line or after a space, not in code or a table. */
function activeSlash(state: EditorState): { from: number; to: number; query: string } | null {
  const sel = state.selection;
  if (!sel.empty) return null;
  const $from = sel.$from;
  if ($from.parent.type.spec.code || isInTable(state)) return null;
  const before = $from.parent.textBetween(Math.max(0, $from.parentOffset - 30), $from.parentOffset, undefined, '\ufffc');
  const m = /(?:^|\s)\/([A-Za-z0-9-]{0,24})$/.exec(before);
  if (!m) return null;
  return { from: $from.pos - m[1].length - 1, to: $from.pos, query: m[1] };
}

function slashMatches(query: string): SlashCmd[] {
  const q = query.trim().toLowerCase();
  if (!q) return SLASH_COMMANDS;
  return SLASH_COMMANDS.filter((c) => c.title.toLowerCase().includes(q) || c.keywords.includes(q));
}

/**
 * A real WYSIWYG editor (TipTap/ProseMirror), markdown-backed so the rest of the
 * document editor keeps treating content as a markdown string. `value` is markdown in,
 * `onChange` emits markdown out (serialized by tiptap-markdown), and a proper
 * ProseMirror document is what actually gets edited — no more plain textarea.
 */
// Real-time collaboration wiring (atlas #602). When present, the editor's content is a Yjs shared
// document synced through Hocuspocus (live cursors via the awareness protocol) instead of the local
// `value` string — so `value`/`setContent` no longer drives content (the CRDT owns it), and history
// is handed to Yjs's undo manager (StarterKit's own history is disabled).
export interface CollabConfig {
  ydoc: Y.Doc;
  provider: HocuspocusProvider;
  user: { name: string; color: string };
}

interface RichTextEditorProps {
  value: string;
  onChange?: (markdown: string) => void;
  editable?: boolean;
  className?: string;
  // Tailwind min-height for the editable area (defaults to the tall doc-editor height). Pass a
  // shorter value like "min-h-[120px]" for compact surfaces such as comment boxes.
  minHeight?: string;
  // Set → real-time co-editing (Yjs + Hocuspocus). Undefined → the normal single-writer editor.
  collab?: CollabConfig;
  // Surfaces the underlying editor instance (used by the collaborative wrapper to seed initial
  // content on the first client and to read markdown for snapshots).
  onEditorReady?: (editor: Editor | null) => void;
  // Set → typing "@" suggests people, issues and docs to reference (like Linear). A person is inserted as
  // "@username" (they're notified and subscribed); an issue or doc as a link.
  mentions?: MentionScope;
  // false → no formatting toolbar (markdown shortcuts still work: **bold**, - list, # heading…). For the
  // Linear-style comment box.
  toolbar?: boolean;
  // Grey text shown while the editor is empty.
  placeholder?: string;
  // Padding / type for the editable area (defaults to "px-4 py-3").
  contentClassName?: string;
  // ⌘/Ctrl + Enter.
  onSubmit?: () => void;
  // Enter sends (calls onSubmit) — Shift+Enter starts a new line. Inside a list, checklist, code block or
  // table Enter keeps its usual job (next item / new line / next row). For the comment box.
  submitOnEnter?: boolean;
  // Set → typing "/" opens the block menu (headings, lists, checklist, media, attach, quote, callout,
  // collapsible section, code, table, divider, date, diagram), and those blocks can be edited.
  blocks?: BlockOptions;
}

function ToolbarButton({
  active,
  disabled,
  onClick,
  title,
  children,
}: {
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      title={title}
      aria-label={title}
      aria-pressed={active}
      onClick={onClick}
      disabled={disabled}
      className={cn(
        'inline-flex h-8 w-8 items-center justify-center rounded text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40',
        active && 'bg-muted text-foreground'
      )}
    >
      {children}
    </button>
  );
}

function Toolbar({ editor }: { editor: Editor }) {
  const sep = <div className="mx-1 h-5 w-px bg-border" />;
  return (
    <div className="flex flex-wrap items-center gap-0.5 border-b bg-muted/30 px-2 py-1">
      <ToolbarButton title="Bold" active={editor.isActive('bold')} onClick={() => editor.chain().focus().toggleBold().run()}>
        <Bold className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Italic" active={editor.isActive('italic')} onClick={() => editor.chain().focus().toggleItalic().run()}>
        <Italic className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Strikethrough" active={editor.isActive('strike')} onClick={() => editor.chain().focus().toggleStrike().run()}>
        <Strikethrough className="h-4 w-4" />
      </ToolbarButton>
      {sep}
      <ToolbarButton title="Heading 1" active={editor.isActive('heading', { level: 1 })} onClick={() => editor.chain().focus().toggleHeading({ level: 1 }).run()}>
        <Heading1 className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Heading 2" active={editor.isActive('heading', { level: 2 })} onClick={() => editor.chain().focus().toggleHeading({ level: 2 }).run()}>
        <Heading2 className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Heading 3" active={editor.isActive('heading', { level: 3 })} onClick={() => editor.chain().focus().toggleHeading({ level: 3 }).run()}>
        <Heading3 className="h-4 w-4" />
      </ToolbarButton>
      {sep}
      <ToolbarButton title="Bullet list" active={editor.isActive('bulletList')} onClick={() => editor.chain().focus().toggleBulletList().run()}>
        <List className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Numbered list" active={editor.isActive('orderedList')} onClick={() => editor.chain().focus().toggleOrderedList().run()}>
        <ListOrdered className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Quote" active={editor.isActive('blockquote')} onClick={() => editor.chain().focus().toggleBlockquote().run()}>
        <Quote className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Code block" active={editor.isActive('codeBlock')} onClick={() => editor.chain().focus().toggleCodeBlock().run()}>
        <Code className="h-4 w-4" />
      </ToolbarButton>
      <div className="flex-1" />
      <ToolbarButton title="Undo" disabled={!editor.can().undo()} onClick={() => editor.chain().focus().undo().run()}>
        <Undo className="h-4 w-4" />
      </ToolbarButton>
      <ToolbarButton title="Redo" disabled={!editor.can().redo()} onClick={() => editor.chain().focus().redo().run()}>
        <Redo className="h-4 w-4" />
      </ToolbarButton>
    </div>
  );
}

export function RichTextEditor({
  value, onChange, editable = true, className, minHeight, collab, onEditorReady, mentions,
  toolbar = true, placeholder, contentClassName, onSubmit, blocks, submitOnEnter,
}: RichTextEditorProps) {
  const submitOnEnterRef = useRef(submitOnEnter);
  submitOnEnterRef.current = submitOnEnter;
  // "/" block menu. Its own refs, read by the key handler (set up once).
  const [slash, setSlash] = useState<(MenuState & { index: number }) | null>(null);
  const slashRef = useRef<(MenuState & { index: number }) | null>(null);
  // Esc closes the "/" menu for that "/" (it stays closed while you keep typing after it).
  const dismissedSlashRef = useRef<number | null>(null);
  // The @-query whose suggestions have arrived (so Enter knows a lookup is still on its way).
  const loadedQueryRef = useRef<string | null>(null);
  slashRef.current = slash;
  const blocksRef = useRef(blocks);
  blocksRef.current = blocks;
  const imageInputRef = useRef<HTMLInputElement>(null);
  const [mermaidDialog, setMermaidDialog] = useState<MermaidDialogState | null>(null);
  const requestMermaidEditRef = useRef<(req: MermaidEditRequest) => void>(() => {});
  requestMermaidEditRef.current = (req) => setMermaidDialog({ title: 'Edit diagram', initialSource: req.source, onSave: req.apply });
  const [empty, setEmpty] = useState(!value);
  const submitRef = useRef(onSubmit);
  submitRef.current = onSubmit;
  // Track the last markdown we emitted so external value-syncs (e.g. restoring a
  // revision) reset the editor, while our own keystroke updates do not (which would
  // otherwise fight the cursor on every change).
  const lastEmitted = useRef<string | null>(null);

  // @-mention typeahead. Refs mirror the state for the editor's key handler (set up once).
  const [menu, setMenu] = useState<MenuState | null>(null);
  const [items, setItems] = useState<RefItem[]>([]);
  const [active, setActive] = useState(0);
  const menuRef = useRef<MenuState | null>(null);
  const itemsRef = useRef<RefItem[]>([]);
  const activeRef = useRef(0);
  const pickRef = useRef<(item: RefItem) => void>(() => {});
  const reqId = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const scopeRef = useRef<MentionScope | undefined>(mentions);
  scopeRef.current = mentions;
  menuRef.current = menu;
  itemsRef.current = items;
  activeRef.current = active;

  const closeMenu = useCallback(() => {
    reqId.current++;
    setMenu(null);
    setItems([]);
    setActive(0);
  }, []);

  const checkSlash = useCallback((ed: Editor) => {
    if (!blocksRef.current || !ed.isEditable) return;
    const hit = activeSlash(ed.state);
    if (hit && dismissedSlashRef.current === hit.from) return;
    dismissedSlashRef.current = null;
    if (!hit) { if (slashRef.current) setSlash(null); return; }
    let coords;
    try { coords = ed.view.coordsAtPos(hit.from); } catch { return; }
    const above = window.innerHeight - coords.bottom < 380;
    setSlash((p) => ({
      ...hit,
      left: Math.min(coords.left, window.innerWidth - 300),
      top: above ? coords.top - 6 : coords.bottom + 6,
      above,
      index: p && p.query === hit.query ? p.index : 0,
    }));
  }, []);

  const checkMention = useCallback((ed: Editor) => {
    const scope = scopeRef.current;
    if (!scope || !ed.isEditable) return;
    const hit = activeMention(ed.state);
    if (!hit) { if (menuRef.current) closeMenu(); return; }
    let coords;
    try { coords = ed.view.coordsAtPos(hit.from); } catch { return; }
    const above = window.innerHeight - coords.bottom < 300;
    setMenu({ ...hit, left: Math.min(coords.left, window.innerWidth - 340), top: above ? coords.top - 6 : coords.bottom + 6, above });
    const id = ++reqId.current;
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      const url = scope.owner && scope.repo
        ? `/repos/${scope.owner}/${scope.repo}/mentions/suggest?q=${encodeURIComponent(hit.query)}`
        : `/workspaces/${scope.slug}/mentions/suggest?q=${encodeURIComponent(hit.query)}`;
      apiFetch<{ items?: RefItem[] }>(url)
        .then((res) => {
          if (id !== reqId.current) return;
          // Group in order: people, issues, docs.
          const rank = (t: string) => ({ user: 0, issue: 1, doc: 2 } as Record<string, number>)[t] ?? 3;
          const list = [...(res?.items ?? [])].sort((a, b) => rank(a.type) - rank(b.type));
          setItems(list);
          setActive(0);
          loadedQueryRef.current = hit.query;
        })
        .catch(() => { if (id === reqId.current) setItems([]); });
    }, 120);
  }, [closeMenu]);

  const editor = useEditor({
    extensions: collab
      ? [
          // Yjs owns undo/redo → disable StarterKit's history to avoid two managers fighting.
          StarterKit.configure({ history: false }),
          Markdown.configure({ html: false, linkify: true, transformPastedText: true, transformCopiedText: true }),
          Collaboration.configure({ document: collab.ydoc }),
          CollaborationCursor.configure({ provider: collab.provider, user: collab.user }),
        ]
      : [
          StarterKit,
          Link,
          Markdown.configure({ html: false, linkify: true, transformPastedText: true, transformCopiedText: true }),
          // Blocks for the "/" menu. Details must come before Callout (both rewrite [!…] blockquotes).
          ...(blocks ? [
            Details,
            Callout,
            InlineImage,
            Mermaid.configure({ onEdit: (req: MermaidEditRequest) => requestMermaidEditRef.current(req) }),
            ...TABLE_EXTENSIONS,
            ...TASK_EXTENSIONS,
          ] : []),
        ],
    // Under collaboration the CRDT is the source of truth — passing `content` would race the sync.
    content: collab ? undefined : (value || ''),
    editable,
    immediatelyRender: false, // required under Next.js SSR
    editorProps: {
      attributes: {
        class: cn('prose prose-sm dark:prose-invert max-w-none focus:outline-none', contentClassName ?? 'px-4 py-3', minHeight ?? 'min-h-[420px]'),
        ...(placeholder ? { 'aria-label': placeholder } : {}),
      },
      // While the @-menu is open, arrows move through it, Enter / Tab pick, Esc closes.
      handleKeyDown: (_view, event) => {
        // Read the "/" and "@" state from the document itself, not only from React state: a key pressed
        // right after typing can arrive before React has re-rendered the menu (Enter would then send the
        // comment, or add a line, instead of picking).
        const liveSlash = blocksRef.current ? activeSlash(_view.state) : null;
        const sl = liveSlash && dismissedSlashRef.current !== liveSlash.from
          ? (slashRef.current && slashRef.current.from === liveSlash.from
              ? { ...slashRef.current, ...liveSlash, index: slashRef.current.query === liveSlash.query ? slashRef.current.index : 0 }
              : { ...liveSlash, left: 0, top: 0, above: false, index: 0 })
          : null;
        if (sl) {
          const list = slashMatches(sl.query);
          if (event.key === 'Escape') { dismissedSlashRef.current = sl.from; setSlash(null); return true; }
          if (list.length) {
            if (event.key === 'ArrowDown') { setSlash({ ...sl, index: (sl.index + 1) % list.length }); return true; }
            if (event.key === 'ArrowUp') { setSlash({ ...sl, index: (sl.index - 1 + list.length) % list.length }); return true; }
            if (event.key === 'Enter' || event.key === 'Tab') { slashRef.current = sl; runSlashRef.current(list[sl.index] ?? list[0]); return true; }
          }
        }
        // An @-query is being typed but its suggestions haven't arrived yet: hold Enter / Tab.
        const liveMention = scopeRef.current ? activeMention(_view.state) : null;
        if (liveMention && (event.key === 'Enter' || event.key === 'Tab') && !itemsRef.current.length
            && loadedQueryRef.current !== liveMention.query) {
          return true;
        }
        if (liveMention && !menuRef.current && itemsRef.current.length && (event.key === 'Enter' || event.key === 'Tab')) {
          menuRef.current = { ...liveMention, left: 0, top: 0, above: false };
        }
        if (!menuRef.current) {
          if (event.key === 'Enter' && (event.metaKey || event.ctrlKey) && submitRef.current) {
            submitRef.current();
            return true;
          }
          if (event.key === 'Enter' && submitOnEnterRef.current && submitRef.current && !event.isComposing && !event.altKey) {
            const $from = _view.state.selection.$from;
            let inBlock = false;   // list, checklist, code or table: Enter keeps its usual meaning there
            for (let d = $from.depth; d > 0; d--) {
              const name = $from.node(d).type.name;
              if (['listItem', 'taskItem', 'codeBlock', 'tableCell', 'tableHeader'].includes(name)) { inBlock = true; break; }
            }
            if (inBlock) return false;
            if (event.shiftKey) {
              // Shift+Enter: a new paragraph (the "next line" Enter used to give).
              return splitBlock(_view.state, _view.dispatch);
            }
            submitRef.current();
            return true;
          }
          return false;
        }
        const list = itemsRef.current;
        if (event.key === 'Escape') { closeMenu(); return true; }
        if (!list.length) return false;
        if (event.key === 'ArrowDown') { setActive((activeRef.current + 1) % list.length); return true; }
        if (event.key === 'ArrowUp') { setActive((activeRef.current - 1 + list.length) % list.length); return true; }
        if (event.key === 'Enter' || event.key === 'Tab') { pickRef.current(list[activeRef.current]); return true; }
        return false;
      },
    },
    onUpdate: ({ editor }) => {
      const md = editor.storage.markdown.getMarkdown();
      lastEmitted.current = md;
      onChange?.(md);
      setEmpty(editor.isEmpty);
      checkMention(editor);
      checkSlash(editor);
    },
    onSelectionUpdate: ({ editor }) => { checkMention(editor); checkSlash(editor); },
    onBlur: () => { setTimeout(() => { if (menuRef.current) closeMenu(); setSlash(null); }, 150); },
  });

  // Run a "/" command: remove the typed "/query" first, then apply the block.
  const runSlashRef = useRef<(cmd: SlashCmd) => void>(() => {});
  runSlashRef.current = (cmd: SlashCmd) => {
    const sl = slashRef.current;
    if (!editor || !sl) return;
    slashRef.current = null;
    setSlash(null);
    editor.chain().focus().deleteRange({ from: sl.from, to: sl.to }).run();
    cmd.run(editor, {
      pickImage: () => imageInputRef.current?.click(),
      attach: blocksRef.current?.onAttachFiles,
      editDiagram: () => setMermaidDialog({
        title: 'Insert diagram',
        initialSource: DEFAULT_MERMAID_SOURCE,
        onSave: (source) => insertMermaid(editor, source),
      }),
    });
  };
  const insertImage = async (file: File) => {
    const upload = blocksRef.current?.uploadImage;
    if (!editor || !upload) return;
    const src = await upload(file);
    // An empty line after the picture, with the caret on it — so typing goes after the image instead of
    // replacing it (a freshly inserted image is otherwise selected).
    if (src) editor.chain().focus().insertContent([{ type: 'image', attrs: { src, alt: file.name } }, { type: 'paragraph' }]).run();
  };

  // Replace "@query" with the pick: a person as "@username ", an issue or doc as a link.
  pickRef.current = (item: RefItem) => {
    const m = menuRef.current;
    if (!editor || !m) return;
    const content = item.type === 'user'
      ? [{ type: 'text', text: item.insert || `@${item.label} ` }]
      : [
          { type: 'text', text: item.label, marks: item.href ? [{ type: 'link', attrs: { href: item.href } }] : [] },
          { type: 'text', text: ' ' },
        ];
    editor.chain().focus().insertContentAt({ from: m.from, to: m.to }, content).run();
    closeMenu();
  };

  useEffect(() => {
    editor?.setEditable(editable);
  }, [editor, editable]);

  useEffect(() => {
    onEditorReady?.(editor);
  }, [editor, onEditorReady]);

  useEffect(() => {
    if (!editor || collab) return; // in collab mode the CRDT drives content, not `value`
    if (value !== lastEmitted.current) {
      editor.commands.setContent(value || '', false);
      lastEmitted.current = value;
      setEmpty(editor.isEmpty);
    }
  }, [value, editor, collab]);

  if (!editor) return null;

  return (
    <div className={cn('flex h-full flex-col', className)}>
      {editable && toolbar && <Toolbar editor={editor} />}
      <div className="relative flex-1 overflow-auto">
        {placeholder && empty && (
          <div aria-hidden className={cn('pointer-events-none absolute left-0 top-0 text-muted-foreground prose prose-sm max-w-none', contentClassName ?? 'px-4 py-3')}>
            <p>{placeholder}</p>
          </div>
        )}
        <EditorContent editor={editor} />
      </div>
      {blocks && (
        <>
          <input ref={imageInputRef} type="file" accept="image/*" hidden
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) insertImage(f); }} />
          <MermaidEditorDialog state={mermaidDialog} onClose={() => setMermaidDialog(null)} />
          <BlockStyles />
        </>
      )}
      {slash && typeof document !== 'undefined' && createPortal(
        <SlashMenu
          state={slash}
          items={slashMatches(slash.query)}
          canAttach={!!blocks?.onAttachFiles}
          canUpload={!!blocks?.uploadImage}
          onHover={(i) => setSlash((p) => (p ? { ...p, index: i } : p))}
          onPick={(c) => runSlashRef.current(c)}
        />,
        document.body,
      )}
      {menu && items.length > 0 && typeof document !== 'undefined' && createPortal(
        <MentionMenu menu={menu} items={items} active={active} onHover={setActive} onPick={(i) => pickRef.current(i)} />,
        document.body,
      )}
    </div>
  );
}

function MentionMenu({ menu, items, active, onHover, onPick }: {
  menu: MenuState; items: RefItem[]; active: number; onHover: (i: number) => void; onPick: (item: RefItem) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [active]);
  return (
    <div
      role="listbox"
      aria-label="Mention"
      ref={listRef}
      style={{ left: menu.left, top: menu.top, transform: menu.above ? 'translateY(-100%)' : undefined }}
      // Keep the editor's focus (and caret) while clicking an option.
      onMouseDown={(e) => e.preventDefault()}
      className="fixed z-[100] max-h-[300px] w-[330px] overflow-y-auto rounded-xl border border-border bg-popover p-1 text-popover-foreground shadow-xl"
    >
      {items.map((item, i) => {
        const header = i === 0 || items[i - 1].type !== item.type;
        const isAgent = item.type === 'user' && item.sublabel === 'agent';
        const closed = item.type === 'issue' && /closed/i.test(item.sublabel || '');
        return (
          <div key={`${item.type}-${item.href ?? item.label}-${i}`}>
            {header && (
              <div className={cn('px-2.5 pb-1 pt-2 text-[11.5px] font-semibold text-muted-foreground', i > 0 && 'mt-1 border-t border-border pt-2.5')}>
                {GROUP_LABEL[item.type] ?? 'Other'}
              </div>
            )}
            <button
              type="button"
              role="option"
              aria-selected={i === active}
              data-index={i}
              onMouseEnter={() => onHover(i)}
              onClick={() => onPick(item)}
              className={cn('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-[13px] outline-none',
                i === active ? 'bg-muted' : 'hover:bg-muted/60')}
            >
              {item.type === 'user' ? (
                <span aria-hidden className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-[10px] font-semibold text-white', tone(item.label))}>
                  {item.label.slice(0, 2).toUpperCase()}
                </span>
              ) : item.type === 'issue' ? (
                closed
                  ? <CheckCircle2 aria-hidden className="h-4 w-4 shrink-0 text-violet-600 dark:text-violet-400" />
                  : <CircleDot aria-hidden className="h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
              ) : (
                <FileText aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
              )}
              <span className="min-w-0 flex-1 truncate">
                {item.type === 'issue' ? (() => {
                  const m = /^(#\d+)\s+(.*)$/.exec(item.label);
                  return m ? <><span className="text-muted-foreground">{m[1]}</span> {m[2]}</> : item.label;
                })() : item.label}
              </span>
              {isAgent && <span className="shrink-0 rounded border border-border px-1.5 text-[11px] text-muted-foreground">Agent</span>}
            </button>
          </div>
        );
      })}
    </div>
  );
}

function SlashMenu({ state, items, canAttach, canUpload, onHover, onPick }: {
  state: MenuState & { index: number };
  items: SlashCmd[];
  canAttach: boolean;
  canUpload: boolean;
  onHover: (i: number) => void;
  onPick: (cmd: SlashCmd) => void;
}) {
  const listRef = useRef<HTMLDivElement>(null);
  const shown = items.filter((c) => (c.id !== 'attach' || canAttach) && (c.id !== 'media' || canUpload));
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${state.index}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [state.index]);
  if (!shown.length) return null;
  return (
    <div
      role="listbox"
      aria-label="Insert block"
      ref={listRef}
      style={{ left: state.left, top: state.top, transform: state.above ? 'translateY(-100%)' : undefined }}
      onMouseDown={(e) => e.preventDefault()}
      className="fixed z-[100] max-h-[360px] w-[290px] overflow-y-auto rounded-xl border border-border bg-popover p-1 text-popover-foreground shadow-xl"
    >
      {shown.map((c, i) => (
        <div key={c.id}>
          {i > 0 && shown[i - 1].group !== c.group && <div aria-hidden className="mx-1 my-1 h-px bg-border" />}
          <button
            type="button"
            role="option"
            aria-selected={i === state.index}
            data-index={i}
            onMouseEnter={() => onHover(i)}
            onClick={() => onPick(c)}
            className={cn('flex w-full items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-left text-[13px] outline-none',
              i === state.index ? 'bg-muted' : 'hover:bg-muted/60')}
          >
            <c.icon aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="flex-1 truncate">{c.title}</span>
            {c.shortcut && <span className="shrink-0 text-[11.5px] tracking-wide text-muted-foreground">{c.shortcut}</span>}
          </button>
        </div>
      ))}
    </div>
  );
}

/** Editor-side styles for the "/" blocks (the read surface has its own, from renderMarkdown). */
function BlockStyles() {
  return (
    <style>{`
.ProseMirror table { border-collapse: collapse; table-layout: fixed; width: 100%; margin: 0.6rem 0; font-size: 0.95em; }
.ProseMirror .doc-table-wrap { overflow-x: auto; }
.ProseMirror th, .ProseMirror td { border: 1px solid hsl(var(--border)); padding: 0.3rem 0.55rem; vertical-align: top; min-width: 3em; position: relative; }
.ProseMirror th { background: hsl(var(--muted)); font-weight: 600; text-align: left; }
.ProseMirror td p, .ProseMirror th p { margin: 0; }
.ProseMirror .selectedCell::after { content: ''; position: absolute; inset: 0; background: hsl(var(--primary) / 0.12); pointer-events: none; }
.ProseMirror ul[data-type="taskList"] { list-style: none; padding-left: 0.1rem; }
.ProseMirror ul[data-type="taskList"] li { display: flex; align-items: flex-start; gap: 0.5rem; }
.ProseMirror ul[data-type="taskList"] li > label { flex-shrink: 0; display: flex; align-items: center; height: 1.6em; user-select: none; }
.ProseMirror ul[data-type="taskList"] li > label input { width: 14px; height: 14px; accent-color: hsl(var(--primary)); cursor: pointer; }
.ProseMirror ul[data-type="taskList"] li > div { flex: 1 1 auto; min-width: 0; }
.ProseMirror ul[data-type="taskList"] li > div p { margin: 0; }
.ProseMirror ul[data-type="taskList"] li[data-checked="true"] > div { color: hsl(var(--muted-foreground)); text-decoration: line-through; }
.ProseMirror img.doc-img { max-width: 100%; border-radius: 8px; border: 1px solid hsl(var(--border)); margin: 0.4rem 0; }
.ProseMirror img.doc-img.ProseMirror-selectednode { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.ProseMirror .doc-callout, .ProseMirror .doc-details { margin: 0.6rem 0; }
.ProseMirror hr { border: none; border-top: 1px solid hsl(var(--border)); margin: 0.9rem 0; }
.ProseMirror hr.ProseMirror-selectednode { border-top-color: hsl(var(--primary)); }
.ProseMirror pre { background: hsl(var(--muted)); border-radius: 8px; padding: 0.7rem 0.85rem; font-size: 0.86em; }
.doc-mermaid-nv { position: relative; margin: 0.6rem 0; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card)); padding: 0.75rem; overflow-x: auto; }
.doc-mermaid-nv.is-selected { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.doc-mermaid-toolbar { display: flex; align-items: center; gap: 6px; margin-bottom: 0.5rem; }
.doc-mermaid-label { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: hsl(var(--muted-foreground)); }
.doc-mermaid-tbtn { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px; border-radius: 7px; border: 1px solid hsl(var(--border)); background: hsl(var(--background)); font-size: 11.5px; font-weight: 600; cursor: pointer; }
.doc-mermaid-tbtn:first-of-type { margin-left: auto; }
.doc-mermaid-tbtn:hover { background: hsl(var(--muted)); }
`}</style>
  );
}
