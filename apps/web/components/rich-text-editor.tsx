'use client';

import { useEffect, useRef } from 'react';
import { useEditor, EditorContent, type Editor } from '@tiptap/react';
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
} from 'lucide-react';
import { cn } from '@/lib/utils';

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

export function RichTextEditor({ value, onChange, editable = true, className, minHeight, collab, onEditorReady }: RichTextEditorProps) {
  // Track the last markdown we emitted so external value-syncs (e.g. restoring a
  // revision) reset the editor, while our own keystroke updates do not (which would
  // otherwise fight the cursor on every change).
  const lastEmitted = useRef<string | null>(null);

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
          Markdown.configure({ html: false, linkify: true, transformPastedText: true, transformCopiedText: true }),
        ],
    // Under collaboration the CRDT is the source of truth — passing `content` would race the sync.
    content: collab ? undefined : (value || ''),
    editable,
    immediatelyRender: false, // required under Next.js SSR
    editorProps: {
      attributes: {
        class: cn('prose prose-sm dark:prose-invert max-w-none focus:outline-none px-4 py-3', minHeight ?? 'min-h-[420px]'),
      },
    },
    onUpdate: ({ editor }) => {
      const md = editor.storage.markdown.getMarkdown();
      lastEmitted.current = md;
      onChange?.(md);
    },
  });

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
    }
  }, [value, editor, collab]);

  if (!editor) return null;

  return (
    <div className={cn('flex h-full flex-col', className)}>
      {editable && <Toolbar editor={editor} />}
      <EditorContent editor={editor} className="flex-1 overflow-auto" />
    </div>
  );
}
