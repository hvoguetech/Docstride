'use client';

import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { CircleDot, FileText, GitPullRequest, ExternalLink, Lock, Users } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { issueHref } from '@/lib/issue-key';

// Mirrors the `_serialize` shape from apps/api/app/api/notes.py.
export interface ApiNote {
  id: string;
  repository_id: string;
  workspace_id: string | null;
  author_id: string | null;
  author_username: string | null;
  is_mine: boolean;
  is_shared: boolean;
  title: string | null;
  body: string;
  tags: string[];
  source: string | null;
  issue_number: number | null;
  doc_id: string | null;
  pr_url: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface NotesListResponse {
  items: ApiNote[];
  total: number;
}

// Deep-link chips for a note's optional issue/doc/PR links. `stopPropagation`
// keeps a click on a chip from also triggering an enclosing card's navigation.
export function NoteLinks({ note, owner, repo }: { note: ApiNote; owner: string; repo: string }) {
  if (!note.issue_number && !note.doc_id && !note.pr_url) return null;
  const chip =
    'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground';
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {note.issue_number ? (
        <Link
          href={issueHref(owner, repo, note.issue_number)}
          onClick={(e) => e.stopPropagation()}
          className={chip}
        >
          <CircleDot className="h-3 w-3" /> #{note.issue_number}
        </Link>
      ) : null}
      {note.doc_id ? (
        <Link
          href={`/${owner}/${repo}/docs/${note.doc_id}`}
          onClick={(e) => e.stopPropagation()}
          className={chip}
        >
          <FileText className="h-3 w-3" /> Doc
        </Link>
      ) : null}
      {note.pr_url ? (
        <a
          href={note.pr_url}
          target="_blank"
          rel="noopener noreferrer"
          onClick={(e) => e.stopPropagation()}
          className={chip}
        >
          <GitPullRequest className="h-3 w-3" /> PR <ExternalLink className="h-3 w-3" />
        </a>
      ) : null}
    </div>
  );
}

// Shared-to-workspace vs personal indicator.
export function NoteVisibilityBadge({ isShared }: { isShared: boolean }) {
  return isShared ? (
    <Badge
      variant="outline"
      className="gap-1 text-[10px] bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950 dark:text-emerald-300"
    >
      <Users className="h-3 w-3" /> Shared
    </Badge>
  ) : (
    <Badge variant="outline" className="gap-1 text-[10px] text-muted-foreground">
      <Lock className="h-3 w-3" /> Private
    </Badge>
  );
}

export interface NoteFormValues {
  title: string;
  body: string;
  tags: string[];
  is_shared: boolean;
  issue_number: number | null;
}

// Parse a comma/space separated tag string into a clean, de-duplicated list.
export function parseTags(raw: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const t of raw.split(',')) {
    const tag = t.trim();
    if (tag && !seen.has(tag)) {
      seen.add(tag);
      out.push(tag);
    }
  }
  return out;
}

// Create/edit dialog. `initial` seeds the fields (edit); omit for a blank create.
export function NoteFormDialog({
  open,
  onOpenChange,
  mode,
  initial,
  onSubmit,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  mode: 'create' | 'edit';
  initial?: Partial<NoteFormValues>;
  onSubmit: (values: NoteFormValues) => Promise<void>;
}) {
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [tags, setTags] = useState('');
  const [isShared, setIsShared] = useState(false);
  const [issueNumber, setIssueNumber] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Reseed the form whenever it opens so a reopened dialog reflects current values.
  useEffect(() => {
    if (open) {
      setTitle(initial?.title ?? '');
      setBody(initial?.body ?? '');
      setTags((initial?.tags ?? []).join(', '));
      setIsShared(initial?.is_shared ?? false);
      setIssueNumber(initial?.issue_number != null ? String(initial.issue_number) : '');
      setError(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = async () => {
    const trimmedBody = body.trim();
    if (!trimmedBody) {
      setError('Note body is required.');
      return;
    }
    const parsedIssue = issueNumber.trim() ? Number(issueNumber.trim()) : null;
    if (parsedIssue !== null && (!Number.isInteger(parsedIssue) || parsedIssue <= 0)) {
      setError('Issue must be a positive number.');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await onSubmit({
        title: title.trim(),
        body: trimmedBody,
        tags: parseTags(tags),
        is_shared: isShared,
        issue_number: parsedIssue,
      });
      onOpenChange(false);
    } catch (err: any) {
      setError(err?.message || 'Failed to save note.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (!saving ? onOpenChange(o) : null)}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{mode === 'create' ? 'New Note' : 'Edit Note'}</DialogTitle>
          <DialogDescription>
            A quick, personal note. Markdown and <code>@mentions</code> are supported. Share it to
            make it readable by your workspace.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4 py-1">
          <div className="space-y-1.5">
            <Label htmlFor="note-title">Title</Label>
            <Input
              id="note-title"
              placeholder="Optional title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              autoFocus
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="note-body">Note</Label>
            <Textarea
              id="note-body"
              placeholder="Write your note in markdown…"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={8}
              className="font-mono text-sm"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="note-tags">Tags</Label>
              <Input
                id="note-tags"
                placeholder="comma, separated"
                value={tags}
                onChange={(e) => setTags(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="note-issue">Link issue #</Label>
              <Input
                id="note-issue"
                inputMode="numeric"
                placeholder="e.g. 173"
                value={issueNumber}
                onChange={(e) => setIssueNumber(e.target.value.replace(/[^0-9]/g, ''))}
              />
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Checkbox
              id="note-shared"
              checked={isShared}
              onCheckedChange={(v) => setIsShared(v === true)}
            />
            <Label htmlFor="note-shared" className="font-normal">
              Share with workspace (read-only for others)
            </Label>
          </div>
          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={saving || !body.trim()}>
            {saving ? 'Saving…' : mode === 'create' ? 'Create Note' : 'Save Changes'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
