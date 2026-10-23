'use client';

import { useEffect, useRef } from 'react';
import { useEditor, EditorContent, type Editor } from '@tiptap/react';
import StarterKit from '@tiptap/starter-kit';
import { Markdown } from 'tiptap-markdown';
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
interface RichTextEditorProps {
  value: string;
  onChange?: (markdown: string) => void;
  editable?: boolean;
  className?: string;
  // Tailwind min-height for the editable area (defaults to the tall doc-editor height). Pass a
  // shorter value like "min-h-[120px]" for compact surfaces such as comment boxes.
  minHeight?: string;
  // Keep the formatting bar pinned to the top of the scrolling pane.
  stickyToolbar?: boolean;
  // Treat each newline as a line break (as the spec reader does) and write it back as a plain
  // newline — otherwise lines written one under another merge into a single paragraph and get
  // saved that way.
  preserveLineBreaks?: boolean;
  // Extra classes on the editable area (e.g. 'rte-doc' for heading / list / code styles).
  contentClassName?: string;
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

function Toolbar({ editor, sticky = false }: { editor: Editor; sticky?: boolean }) {
  const sep = <div className="mx-1 h-5 w-px bg-border" />;
  return (
    <div className={cn('flex flex-wrap items-center gap-0.5 border-b px-2 py-1', sticky ? 'sticky top-0 z-10 bg-background' : 'bg-muted/30')}>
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
  value, onChange, editable = true, className, minHeight, stickyToolbar = false, preserveLineBreaks = false, contentClassName,
}: RichTextEditorProps) {
  // Track the last markdown we emitted so external value-syncs (e.g. restoring a
  // revision) reset the editor, while our own keystroke updates do not (which would
  // otherwise fight the cursor on every change).
  const lastEmitted = useRef<string | null>(null);

  const editor = useEditor({
    extensions: [
      StarterKit,
      Markdown.configure({ html: false, linkify: true, transformPastedText: true, transformCopiedText: true, breaks: preserveLineBreaks }),
    ],
    // With preserveLineBreaks a line break is saved as a plain newline instead of tiptap-markdown's
    // backslash + newline (which the reader would show as a stray "\\"). tiptap-markdown looks up
    // each extension's storage.markdown on every save; hardBreak has no storage of its own, so the
    // serializer is attached to the extension instance here.
    onBeforeCreate: ({ editor }) => {
      if (!preserveLineBreaks) return;
      const hardBreak = editor.extensionManager.extensions.find((e) => e.name === 'hardBreak') as
        | { storage?: Record<string, unknown> }
        | undefined;
      if (!hardBreak) return;
      hardBreak.storage = {
        ...(hardBreak.storage || {}),
        markdown: {
          serialize(state: { write: (s: string) => void }, node: { type: unknown }, parent: { childCount: number; child: (i: number) => { type: unknown } }, index: number) {
            // Same rule as tiptap-markdown: no break after the last thing on the line.
            for (let i = index + 1; i < parent.childCount; i++) {
              if (parent.child(i).type !== node.type) { state.write('\n'); return; }
            }
          },
        },
      };
    },
    content: value || '',
    editable,
    immediatelyRender: false, // required under Next.js SSR
    editorProps: {
      attributes: {
        class: cn('prose prose-sm dark:prose-invert max-w-none focus:outline-none px-4 py-3', minHeight ?? 'min-h-[420px]', contentClassName),
      },
    },
    onUpdate: ({ editor }) => {
      const md = editor.storage.markdown.getMarkdown();
      lastEmitted.current = md;
      onChange?.(md);
    },
  });

  useEffect(() => {
    // emitUpdate=false: setEditable otherwise fires an 'update', which onChange took for an edit
    // (an untouched document showed as having unsaved changes).
    if (editor && editor.isEditable !== editable) editor.setEditable(editable, false);
  }, [editor, editable]);

  useEffect(() => {
    if (!editor) return;
    if (value !== lastEmitted.current) {
      editor.commands.setContent(value || '', false);
      lastEmitted.current = value;
    }
  }, [value, editor]);

  if (!editor) return null;

  return (
    <div className={cn('flex h-full flex-col', className)}>
      {editable && <Toolbar editor={editor} sticky={stickyToolbar} />}
      <EditorContent editor={editor} className="flex-1 overflow-auto" />
    </div>
  );
}
