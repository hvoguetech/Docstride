'use client';

/**
 * Edit and delete your own comments.
 *
 * The page provides CommentOwnerContext (who you are + the edit/delete calls); every comment card
 * then shows a "⋯" menu — Edit, Delete — on the comments YOU wrote and nothing on anyone else's.
 * Delete asks "Delete this comment?" in place before anything is removed.
 */

import { createContext, useContext, useState } from 'react';
import { Loader2, MoreHorizontal, Pencil, Trash2 } from 'lucide-react';
import { MentionTextarea } from '@/components/mention-textarea';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';

export interface CommentOwner {
  /** Your username — a comment is yours when its author matches. */
  meName: string | null;
  /** Save new text. Rejects when it fails (the caller has already shown the reason). */
  edit: (id: string, body: string) => Promise<void>;
  /** Delete the comment. Rejects when it fails. */
  remove: (id: string) => Promise<void>;
}

export const CommentOwnerContext = createContext<CommentOwner | null>(null);

export const isMine = (owner: CommentOwner | null, author?: string | null) =>
  !!owner && !!owner.meName && !!author && owner.meName === author;

/** The "⋯" menu on one of your comments (renders nothing on other people's). */
export function OwnCommentMenu({ id, author, onEdit, className }: {
  id: string; author?: string | null; onEdit: () => void; className?: string;
}) {
  const owner = useContext(CommentOwnerContext);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!owner || !isMine(owner, author)) return null;

  if (confirming) {
    return (
      <span className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap text-[11.5px] ${className ?? ''}`} role="group" aria-label="Confirm delete">
        <span className="text-muted-foreground">Delete this comment?</span>
        <button type="button" disabled={busy}
          className="rounded px-1.5 py-0.5 font-medium text-destructive hover:bg-destructive/10 disabled:opacity-50"
          onClick={async () => {
            setBusy(true);
            try { await owner.remove(id); } catch { setBusy(false); setConfirming(false); }
          }}>
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Delete'}
        </button>
        <button type="button" disabled={busy} className="rounded px-1.5 py-0.5 text-muted-foreground hover:text-foreground"
          onClick={() => setConfirming(false)}>
          Cancel
        </button>
      </span>
    );
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" aria-label="Comment actions" title="Edit or delete your comment"
          className={`rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground ${className ?? ''}`}>
          <MoreHorizontal className="h-3.5 w-3.5" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-36">
        <DropdownMenuItem onSelect={onEdit}><Pencil className="mr-2 h-3.5 w-3.5" />Edit</DropdownMenuItem>
        <DropdownMenuItem onSelect={() => setConfirming(true)} className="text-destructive focus:text-destructive">
          <Trash2 className="mr-2 h-3.5 w-3.5" />Delete
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The box that replaces a comment's text while you edit it. Esc cancels, ⌘/Ctrl+Enter saves. */
export function CommentEditBox({ id, slug, initial, onDone }: {
  id: string; slug: string; initial: string; onDone: () => void;
}) {
  const owner = useContext(CommentOwnerContext);
  const [text, setText] = useState(initial);
  const [busy, setBusy] = useState(false);
  const changed = text.trim() !== initial.trim();
  const canSave = !!text.trim() && changed && !busy;

  const save = async () => {
    if (!canSave || !owner) return;
    setBusy(true);
    try { await owner.edit(id, text.trim()); onDone(); } catch { setBusy(false); }   // stays open on failure
  };

  return (
    <div className="mt-1">
      <MentionTextarea slug={slug} value={text} onChange={(e) => setText(e.target.value)} rows={3} autoFocus
        aria-label="Edit comment" className="text-[13px]"
        onKeyDown={(e) => {
          if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onDone(); }
          else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void save(); }
        }} />
      <div className="mt-1 flex items-center justify-end gap-2">
        <Button variant="ghost" size="sm" className="h-7 px-2 text-xs" onClick={onDone} disabled={busy}>Cancel</Button>
        <Button size="sm" className="h-7 px-3 text-xs" onClick={() => void save()} disabled={!canSave}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Save'}
        </Button>
      </div>
    </div>
  );
}
