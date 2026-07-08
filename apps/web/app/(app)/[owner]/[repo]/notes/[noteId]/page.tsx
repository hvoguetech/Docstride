'use client';

import { useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { formatDateTime } from '@/lib/format-date';
import { renderMarkdown } from '@/lib/markdown';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Skeleton } from '@/components/ui/skeleton';
import { Separator } from '@/components/ui/separator';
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
import { Pencil, Trash2, Users, Lock, ArrowLeft, Rocket, FileText, CircleDot, ChevronDown } from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiNote,
  NoteLinks,
  NoteVisibilityBadge,
  NoteFormDialog,
  NoteFormValues,
} from '../note-shared';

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
        router.push(`/${owner}/${repo}/issues/${res.note.issue_number}`);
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

  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Notes', href: `/${owner}/${repo}/notes` },
    { title: note?.title || 'Note', isCurrentPage: true },
  ];

  return (
    <div className="min-h-screen bg-background">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 max-w-3xl">
        <Button
          variant="ghost"
          size="sm"
          className="mb-4 -ml-2"
          onClick={() => router.push(`/${owner}/${repo}/notes`)}
        >
          <ArrowLeft className="h-4 w-4 mr-1" />
          All notes
        </Button>

        {isLoading && (
          <div className="space-y-4">
            <Skeleton className="h-8 w-2/3" />
            <Skeleton className="h-4 w-40" />
            <Skeleton className="h-40 w-full" />
          </div>
        )}

        {error && !isLoading && (
          <Card>
            <CardContent className="py-12 text-center text-muted-foreground">
              <p className="font-medium">Note not found</p>
              <p className="text-sm mt-1">
                It may have been deleted, or you don&apos;t have access. {error.message}
              </p>
            </CardContent>
          </Card>
        )}

        {note && !isLoading && (
          <div className="space-y-5">
            {/* Header */}
            <div className="flex items-start justify-between gap-4">
              <div className="min-w-0">
                <h1 className="text-2xl font-bold break-words">
                  {note.title || <span className="text-muted-foreground italic">Untitled note</span>}
                </h1>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                  <NoteVisibilityBadge isShared={note.is_shared} />
                  <span>{note.is_mine ? 'You' : `@${note.author_username ?? 'unknown'}`}</span>
                  {note.created_at && <span>· created {formatDateTime(note.created_at)}</span>}
                  {note.updated_at && note.updated_at !== note.created_at && (
                    <span>· edited {formatDateTime(note.updated_at)}</span>
                  )}
                </div>
              </div>
              {note.is_mine && (
                <div className="flex shrink-0 items-center gap-2">
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="outline" size="sm" disabled={busy}>
                        <Rocket className="h-4 w-4 mr-1.5" /> Promote
                        <ChevronDown className="h-4 w-4 ml-1" />
                      </Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end" className="w-56">
                      <DropdownMenuItem onClick={() => promote('document')} disabled={busy}>
                        <FileText className="h-4 w-4 mr-2" />
                        {note.doc_id ? 'View linked document' : 'To document (enters agent context)'}
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => promote('issue')} disabled={busy}>
                        <CircleDot className="h-4 w-4 mr-2" />
                        {note.issue_number ? `View issue #${note.issue_number}` : 'To issue (tracked work)'}
                      </DropdownMenuItem>
                    </DropdownMenuContent>
                  </DropdownMenu>
                  <Button variant="outline" size="sm" onClick={toggleShare} disabled={busy}>
                    {note.is_shared ? (
                      <>
                        <Lock className="h-4 w-4 mr-1.5" /> Make private
                      </>
                    ) : (
                      <>
                        <Users className="h-4 w-4 mr-1.5" /> Share
                      </>
                    )}
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => setShowEdit(true)} disabled={busy}>
                    <Pencil className="h-4 w-4 mr-1.5" /> Edit
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    className="text-destructive hover:text-destructive"
                    onClick={() => setShowDelete(true)}
                    disabled={busy}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              )}
            </div>

            {/* Tags + links */}
            {((note.tags ?? []).length > 0 || note.issue_number || note.doc_id || note.pr_url) && (
              <div className="flex flex-wrap items-center gap-2">
                {(note.tags ?? []).map((t) => (
                  <Badge key={t} variant="secondary" className="text-[10px]">
                    {t}
                  </Badge>
                ))}
                <NoteLinks note={note} owner={owner} repo={repo} />
              </div>
            )}

            <Separator />

            {/* Body */}
            <div
              className="prose prose-sm max-w-none text-foreground"
              dangerouslySetInnerHTML={{ __html: renderMarkdown(note.body, { mentions: true }) }}
            />
          </div>
        )}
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
