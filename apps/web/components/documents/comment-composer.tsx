'use client';

/**
 * CommentComposer — the GitHub-style comment box used for comments on a document.
 *
 *   • Write / Preview tabs (Preview renders the same Markdown the document itself uses);
 *   • a formatting toolbar (heading, bold, italic, quote, code, link, lists, @mention);
 *   • the commented text shown above the box when the comment is about a specific line;
 *   • Cancel / Comment buttons — ⌘/Ctrl + Enter also submits, Esc cancels;
 *   • batch review (when `onAddToReview` is given): an "Add to review" button that holds the comment
 *     as a private draft until the review is submitted. Once a review is under way (`reviewing`),
 *     "Add to review" becomes the primary action (and ⌘/Ctrl + Enter), "Comment now" the secondary;
 *   • @-mentions of people, issues and docs through the shared MentionTextarea;
 *   • files: a 📎 button, "Paste, drop, or click to add files", drag-and-drop onto the box and pasted
 *     screenshots (when `uploadPath` is given). Files upload as they are added; their ids go to
 *     `onSubmit` with the text, and the comment can't be sent while one is still uploading.
 *
 * It owns only the draft. The caller posts the comment (`onSubmit`) and closes the box; if posting
 * fails the caller simply doesn't close it, so the draft is never lost.
 */

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { AtSign, Bold, Code2, Heading, Italic, Link as LinkIcon, List, ListOrdered, Loader2, Quote } from 'lucide-react';
import { MentionTextarea } from '@/components/mention-textarea';
import { Textarea } from '@/components/ui/textarea';
import { renderMarkdown } from '@/lib/render-markdown';
import { cn } from '@/lib/utils';
import { applyFormat, type FormatKind } from './comment-format';
import { AttachButton, AttachHint, ComposerFileStrip, DropOverlay, useCommentFiles, useFileDrop } from './comment-files';

const TOOLS: { kind: FormatKind; label: string; Icon: typeof Bold }[] = [
  { kind: 'heading', label: 'Heading', Icon: Heading },
  { kind: 'bold', label: 'Bold', Icon: Bold },
  { kind: 'italic', label: 'Italic', Icon: Italic },
  { kind: 'quote', label: 'Quote', Icon: Quote },
  { kind: 'code', label: 'Code', Icon: Code2 },
  { kind: 'link', label: 'Link', Icon: LinkIcon },
  { kind: 'bullet', label: 'Bulleted list', Icon: List },
  { kind: 'numbered', label: 'Numbered list', Icon: ListOrdered },
  { kind: 'mention', label: 'Mention someone', Icon: AtSign },
];

export interface CommentComposerProps {
  /** Workspace slug — powers the @mention typeahead (without it the box is a plain text area). */
  slug?: string;
  /** Post the comment (with the ids of the files attached to it). Resolve when done; the caller closes the box on success. */
  onSubmit: (body: string, attachmentIds: string[]) => Promise<void> | void;
  /** Where files are uploaded (`/workspaces/<slug>/documents/<id>/attachments`). Without it the box takes no files. */
  uploadPath?: string;
  onCancel: () => void;
  /** The text being commented on, shown above the box. */
  quote?: string | null;
  placeholder?: string;
  submitLabel?: string;
  /** Batch review: hold the comment as a pending draft (sent later with "Submit review"). */
  onAddToReview?: (body: string, attachmentIds: string[]) => Promise<void> | void;
  /** A review is already under way, so adding to it is the primary action. */
  reviewing?: boolean;
  autoFocus?: boolean;
  className?: string;
}

export function CommentComposer({
  slug, onSubmit, uploadPath, onCancel, quote, placeholder = 'Leave a comment… @ to mention',
  submitLabel = 'Comment', onAddToReview, reviewing = false, autoFocus = true, className,
}: CommentComposerProps) {
  const [body, setBody] = useState('');
  const [tab, setTab] = useState<'write' | 'preview'>('write');
  const [busy, setBusy] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const pendingSel = useRef<{ start: number; end: number } | null>(null);
  const focusOnWrite = useRef(false);
  const files = useCommentFiles(uploadPath);
  const drop = useFileDrop(files);
  const uid = useId();
  const tabId = (t: string) => `${uid}-tab-${t}`;
  const panelId = `${uid}-panel`;

  const textarea = () => rootRef.current?.querySelector('textarea') ?? null;

  // After a toolbar edit the text has changed under the caret; put the selection back where the
  // edit says it belongs. Also hand focus back to the textarea when returning from Preview.
  useEffect(() => {
    const el = textarea();
    if (!el) return;
    const sel = pendingSel.current;
    if (sel) {
      pendingSel.current = null;
      el.focus();
      el.setSelectionRange(sel.start, sel.end);
    } else if (focusOnWrite.current && tab === 'write') {
      el.focus();
    }
    focusOnWrite.current = false;
  }, [body, tab]);

  const format = (kind: FormatKind) => {
    const el = textarea();
    const r = applyFormat(kind, body, el?.selectionStart ?? body.length, el?.selectionEnd ?? body.length);
    pendingSel.current = { start: r.selStart, end: r.selEnd };
    setBody(r.value);
  };

  const send = async (to: 'now' | 'review') => {
    const text = body.trim();
    if (!text || busy || files.uploading) return;
    const post = to === 'review' && onAddToReview ? onAddToReview : onSubmit;
    setBusy(true);
    try { await post(text, files.ids); } finally { setBusy(false); }
  };
  // Which action the primary button and ⌘/Ctrl + Enter take.
  const reviewFirst = !!onAddToReview && reviewing;
  const primary = () => send(reviewFirst ? 'review' : 'now');

  const onTextKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void primary(); }
    else if (e.key === 'Escape') { e.preventDefault(); onCancel(); }
  };

  // ←/→ move between the Write and Preview tabs (WAI-ARIA tabs pattern).
  const onTabKeyDown = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const next = tab === 'write' ? 'preview' : 'write';
    setTab(next);
    document.getElementById(tabId(next))?.focus();
  };

  const tabButton = (t: 'write' | 'preview', text: string) => (
    <button type="button" role="tab" id={tabId(t)} aria-selected={tab === t} aria-controls={panelId}
      tabIndex={tab === t ? 0 : -1}
      onClick={() => { if (tab !== t) { focusOnWrite.current = t === 'write'; setTab(t); } }}
      onKeyDown={onTabKeyDown}
      className={cn(
        '-mb-px rounded-t-md border border-b-0 px-3 py-1.5 text-[12.5px] font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring',
        tab === t ? 'border-border bg-card text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground',
      )}>
      {text}
    </button>
  );

  return (
    <div ref={rootRef} role="group" aria-label="New comment" {...drop.handlers}
      className={cn('relative rounded-lg border border-border bg-card shadow-sm', className)}>
      {drop.dragging && <DropOverlay />}
      {quote && (
        <div className="mx-2.5 mt-2.5 line-clamp-2 rounded-md border-l-2 border-warning bg-warning/10 px-2.5 py-1.5 text-[12px] italic text-muted-foreground">
          “{quote}”
        </div>
      )}
      <div className="mt-2 flex items-end justify-between gap-2 rounded-t-lg border-b border-border bg-muted/40 px-2 pt-1.5">
        <div role="tablist" aria-label="Comment editor" className="flex gap-1">
          {tabButton('write', 'Write')}
          {tabButton('preview', 'Preview')}
        </div>
        {tab === 'write' && (
          <div role="toolbar" aria-label="Formatting" className="flex items-center gap-0.5 pb-1">
            {TOOLS.map(({ kind, label, Icon }) => (
              <button key={kind} type="button" aria-label={label} title={label}
                onMouseDown={(e) => e.preventDefault()}   // keep the caret and selection in the textarea
                onClick={() => format(kind)}
                className="grid h-7 w-7 place-items-center rounded text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                <Icon aria-hidden className="h-3.5 w-3.5" />
              </button>
            ))}
            {files.enabled && (
              <>
                <span aria-hidden className="mx-0.5 h-4 w-px bg-border" />
                <AttachButton files={files} />
              </>
            )}
          </div>
        )}
      </div>
      <div id={panelId} role="tabpanel" aria-labelledby={tabId(tab)} className="p-2.5">
        {tab === 'write' ? (
          slug ? (
            <MentionTextarea slug={slug} autoFocus={autoFocus} rows={4} value={body}
              onChange={(e) => setBody(e.target.value)} onKeyDown={onTextKeyDown}
              placeholder={placeholder} aria-label="Comment"
              className="min-h-[96px] resize-y bg-background text-[13px]" />
          ) : (
            <Textarea autoFocus={autoFocus} rows={4} value={body}
              onChange={(e) => setBody(e.target.value)} onKeyDown={onTextKeyDown}
              placeholder={placeholder} aria-label="Comment"
              className="min-h-[96px] resize-y bg-background text-[13px]" />
          )
        ) : body.trim() ? (
          <div className="prose prose-sm min-h-[96px] max-w-none text-[13px] dark:prose-invert"
            dangerouslySetInnerHTML={{ __html: renderMarkdown(body) }} />
        ) : (
          <p className="min-h-[96px] text-[13px] text-muted-foreground">Nothing to preview</p>
        )}
        {files.enabled && (
          <div className="mt-2 space-y-2">
            <ComposerFileStrip files={files} />
            {tab === 'write' && <AttachHint files={files} />}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 px-2.5 pb-2.5">
        <span className="text-[11.5px] text-muted-foreground">
          {files.uploading ? 'Uploading files…'
            : `Markdown is supported · ⌘/Ctrl + Enter to ${reviewFirst ? 'add to your review' : 'comment'}`}
        </span>
        <div className="flex gap-2">
          <button type="button" onClick={onCancel}
            className="rounded-md border border-border bg-card px-3 py-1.5 text-[12.5px] font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            Cancel
          </button>
          {onAddToReview && (
            <button type="button" onClick={() => void send(reviewFirst ? 'now' : 'review')}
              disabled={!body.trim() || busy || files.uploading}
              title={reviewFirst ? 'Post this comment on its own, right away'
                : 'Save as a draft; send it with your other comments when you submit the review'}
              className="rounded-md border border-border bg-card px-3 py-1.5 text-[12.5px] font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50">
              {reviewFirst ? 'Comment now' : 'Add to review'}
            </button>
          )}
          <button type="button" onClick={() => void primary()} disabled={!body.trim() || busy || files.uploading}
            className="inline-flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-[12.5px] font-semibold text-primary-foreground hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:opacity-50">
            {busy && <Loader2 aria-hidden className="h-3 w-3 animate-spin" />} {reviewFirst ? 'Add to review' : submitLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
