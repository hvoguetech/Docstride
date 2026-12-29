'use client';

import { useState } from 'react';
import Link from '@/components/app-link';
import { useParams, useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { formatDateTime } from '@/lib/format-date';
import { cn } from '@/lib/utils';
import { renderMarkdown } from '@/lib/markdown';
import { Button } from '@/components/ui/button';
import { AssistantSlot } from '@/components/workspace/assistant-shell';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Pencil, Trash2, Users, Lock, ChevronLeft, Rocket, FileText, CircleDot, ChevronDown, Link as LinkIcon, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiNote,
  NoteLinks,
  NoteVisibilityBadge,
  NoteFormDialog,
  NoteFormValues,
} from '../note-shared';
import { issueHref } from '@/lib/issue-key';

// Response of POST /notes/{id}/promote — the (updated) note plus a ref to the target.
interface PromoteResult {
  target: 'document' | 'issue';
  already_promoted: boolean;
  note: ApiNote;
  document?: { id: string; title: string | null };
  issue?: { id: string; number: number; title: string | null };
}

export default function NoteDetailPage() {
  const params = useParams<{ owner: string; repo: string; noteId: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const noteId = params.noteId;
  const router = useRouter();
  const queryClient = useQueryClient();

  const [showEdit, setShowEdit] = useState(false);
  const [showDelete, setShowDelete] = useState(false);
  const [busy, setBusy] = useState(false);

  const { data: note, isLoading, error } = useApiQuery<ApiNote>(
    queryKeys.notes.detail(owner, repo, noteId),
    `/repos/${owner}/${repo}/notes/${noteId}`,
  );

  const refresh = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.notes.detail(owner, repo, noteId) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.notes.all(owner, repo) }),
    ]);

  const handleEdit = async (values: NoteFormValues) => {
    await apiFetch(`/repos/${owner}/${repo}/notes/${noteId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        title: values.title || null,
        body: values.body,
        tags: values.tags,
        is_shared: values.is_shared,
        issue_number: values.issue_number,
      }),
    });
    await refresh();
    toast.success('Note updated');
  };

  const toggleShare = async () => {
    if (!note) return;
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/notes/${noteId}/${note.is_shared ? 'unshare' : 'share'}`, {
        method: 'POST',
      });
      await refresh();
      toast.success(note.is_shared ? 'Note is now private' : 'Note shared with workspace');
    } catch (err: any) {
      toast.error(err?.message || 'Failed to update sharing');
    } finally {
      setBusy(false);
    }
  };

  const promote = async (target: 'document' | 'issue') => {
    setBusy(true);
    try {
      const res = await apiFetch<PromoteResult>(
        `/repos/${owner}/${repo}/notes/${noteId}/promote?target=${target}`,
        { method: 'POST' },
      );
      await refresh();
      if (target === 'document' && res.note.doc_id) {
        toast.success(res.already_promoted ? 'Already a document' : 'Promoted to document');
        router.push(`/${owner}/${repo}/docs/${res.note.doc_id}`);
      } else if (target === 'issue' && res.note.issue_number) {
        toast.success(
          res.already_promoted
            ? `Already issue #${res.note.issue_number}`
            : `Filed issue #${res.note.issue_number}`,
        );
        router.push(issueHref(owner, repo, res.note.issue_number));
      }
    } catch (err: any) {
      toast.error(err?.message || 'Failed to promote note');
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    setBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/notes/${noteId}`, { method: 'DELETE' });
      await queryClient.invalidateQueries({ queryKey: queryKeys.notes.all(owner, repo) });
      toast.success('Note deleted');
      router.push(`/${owner}/${repo}/notes`);
    } catch (err: any) {
      toast.error(err?.message || 'Failed to delete note');
      setBusy(false);
      setShowDelete(false);
    }
  };

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      toast.success('Link copied');
    } catch {
      toast.error('Could not copy the link');
    }
  };

  // The same pressed-in action group as an issue's top bar.
  const wellItem = 'inset-well-item inline-flex h-[26px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium text-foreground/75 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=open]:bg-card data-[state=open]:text-foreground';
  const wellIcon = 'inset-well-item grid h-[26px] w-[30px] place-items-center rounded-[7px] text-foreground/75 outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=open]:bg-card data-[state=open]:text-foreground';
  const wellDivider = <span aria-hidden className="h-4 w-px shrink-0 bg-foreground/15" />;

  // Top bar: back to Notes and where you are; the note's actions on the right (yours only).
  const topBar = (
    <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border px-4">
      <Link
        href={`/${owner}/${repo}/notes`}
        className="inline-flex h-7 shrink-0 items-center gap-1 rounded-md pl-1 pr-2 text-[13px] font-medium text-foreground/75 outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
      >
        <ChevronLeft aria-hidden className="h-4 w-4" />
        Notes
      </Link>
      <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted-foreground">
        <span aria-hidden>/</span>
        <Link href={`/${owner}/${repo}`} className="truncate rounded-sm outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring">
          {repo}
        </Link>
        <span aria-hidden>/</span>
        <span aria-current="page" className="truncate font-semibold text-foreground">{note?.title || 'Note'}</span>
      </nav>
      {note && (
        <div className="ml-auto flex shrink-0 items-center gap-2.5">
          <div role="group" aria-label="Note actions" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
            <button type="button" onClick={copyLink} aria-label="Copy link" title="Copy link" className={wellIcon}>
              <LinkIcon aria-hidden className="h-3.5 w-3.5" />
            </button>
            {note.is_mine && (
              <>
                {wellDivider}
                <button type="button" onClick={() => setShowEdit(true)} disabled={busy} className={wellItem}>
                  <Pencil aria-hidden className="h-3.5 w-3.5" /> Edit
                </button>
                <button type="button" onClick={toggleShare} disabled={busy} className={wellItem}>
                  {note.is_shared
                    ? <><Lock aria-hidden className="h-3.5 w-3.5" /> Make private</>
                    : <><Users aria-hidden className="h-3.5 w-3.5" /> Share</>}
                </button>
                <DropdownMenu>
                  <DropdownMenuTrigger disabled={busy} className={wellItem}>
                    <Rocket aria-hidden className="h-3.5 w-3.5" /> Promote
                    <ChevronDown aria-hidden className="h-3 w-3 opacity-60" />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="w-56">
                    <DropdownMenuItem onClick={() => promote('document')} disabled={busy}>
                      <FileText className="mr-2 h-4 w-4" />
                      {note.doc_id ? 'View linked document' : 'To document (enters agent context)'}
                    </DropdownMenuItem>
                    <DropdownMenuItem onClick={() => promote('issue')} disabled={busy}>
                      <CircleDot className="mr-2 h-4 w-4" />
                      {note.issue_number ? `View issue #${note.issue_number}` : 'To issue (tracked work)'}
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
                {wellDivider}
                <button
                  type="button"
                  onClick={() => setShowDelete(true)}
                  disabled={busy}
                  aria-label="Delete note"
                  title="Delete note"
                  className={cn(wellIcon, 'text-destructive hover:text-destructive')}
                >
                  <Trash2 aria-hidden className="h-3.5 w-3.5" />
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </header>
  );

  return (
    // Edge to edge, like an issue's page: the top bar, then the note (scrolling on its own) with the
    // Assistant strip on the right.
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {topBar}
      <div className="flex min-h-0 flex-1">
        <div className="min-w-0 flex-1 overflow-y-auto">
          {isLoading ? (
            <div className="flex flex-col items-center justify-center py-24 text-center">
              <Loader2 className="mb-3 h-6 w-6 animate-spin text-muted-foreground" />
              <p className="text-sm text-muted-foreground">Loading note…</p>
            </div>
          ) : error || !note ? (
            <div className="flex flex-col items-center justify-center py-24 text-center">
              <h1 className="mb-1 text-lg font-semibold">Note not found</h1>
              <p className="mb-4 max-w-md text-sm text-muted-foreground">
                It may have been deleted, or you don&apos;t have access.{error ? ` ${error.message}` : ''}
              </p>
              <Link href={`/${owner}/${repo}/notes`} className="rounded-md border px-3 py-1.5 text-sm transition-colors hover:bg-muted">
                Back to Notes
              </Link>
            </div>
          ) : (
            <div className="mx-auto w-full max-w-[980px] space-y-5 px-6 pb-10 pt-6 lg:px-8">
              <div>
                <h1 className="break-words text-[22px] font-bold leading-7 tracking-tight">
                  {note.title || <span className="font-semibold italic text-muted-foreground">Untitled note</span>}
                </h1>
                <div className="mt-2.5 flex flex-wrap items-center gap-2 text-[13px] text-muted-foreground">
                  <NoteVisibilityBadge isShared={note.is_shared} />
                  <span>{note.is_mine ? 'by you' : `by ${note.author_username ?? 'unknown'}`}</span>
                  {note.created_at && <span>· created {formatDateTime(note.created_at)}</span>}
                  {note.updated_at && note.updated_at !== note.created_at && (
                    <span>· edited {formatDateTime(note.updated_at)}</span>
                  )}
                </div>
                {((note.tags ?? []).length > 0 || note.issue_number || note.doc_id || note.pr_url) && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {(note.tags ?? []).map((t) => (
                      <span
                        key={t}
                        className="inline-flex h-[19px] shrink-0 items-center rounded-full border border-border bg-foreground/[0.04] px-2 text-[11px] font-semibold leading-none text-foreground/75"
                      >
                        {t}
                      </span>
                    ))}
                    <NoteLinks note={note} owner={owner} repo={repo} />
                  </div>
                )}
              </div>
              <div className="rounded-xl border border-border px-5 py-4">
                {note.body ? (
                  <div
                    className="prose prose-sm max-w-none text-foreground dark:prose-invert"
                    dangerouslySetInnerHTML={{ __html: renderMarkdown(note.body, { mentions: true }) }}
                  />
                ) : (
                  <p className="text-sm italic text-muted-foreground">This note is empty.</p>
                )}
              </div>
            </div>
          )}
        </div>
        {/* The Assistant: a slim strip, or (once opened) the pane — in this row, below the top bar. */}
        <AssistantSlot />
      </div>

      {note && (
        <NoteFormDialog
          open={showEdit}
          onOpenChange={setShowEdit}
          mode="edit"
          initial={{
            title: note.title ?? '',
            body: note.body,
            tags: note.tags ?? [],
            is_shared: note.is_shared,
            issue_number: note.issue_number,
          }}
          onSubmit={handleEdit}
        />
      )}

      {/* Delete confirmation */}
      <Dialog open={showDelete} onOpenChange={(o) => (!busy ? setShowDelete(o) : null)}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Delete note?</DialogTitle>
            <DialogDescription>
              This permanently deletes the note. This action cannot be undone.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowDelete(false)} disabled={busy}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={handleDelete} disabled={busy}>
              {busy ? 'Deleting…' : 'Delete'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
