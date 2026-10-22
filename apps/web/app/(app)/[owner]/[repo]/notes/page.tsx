'use client';

import { useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { formatDate } from '@/lib/format-date';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { StickyNote, Search, Plus, X } from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiNote,
  NotesListResponse,
  NoteLinks,
  NoteVisibilityBadge,
  NoteFormDialog,
  NoteFormValues,
} from './note-shared';

// A compact plain-text preview of a markdown body for list cards.
function bodyPreview(body: string, max = 180): string {
  const text = body.replace(/[#*`>_~-]/g, '').replace(/\s+/g, ' ').trim();
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

export default function NotesPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const router = useRouter();
  const queryClient = useQueryClient();

  const [q, setQ] = useState('');
  const [tag, setTag] = useState('all');
  const [issue, setIssue] = useState('');
  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);

  // Fetch the full list once (own + workspace-shared) and filter client-side —
  // instant search and a complete tag universe at personal-note volume.
  const { data, isLoading, error } = useApiQuery<NotesListResponse>(
    queryKeys.notes.list(owner, repo),
    `/repos/${owner}/${repo}/notes`,
  );
  const notes = data?.items ?? [];

  const allTags = useMemo(() => {
    const s = new Set<string>();
    notes.forEach((n) => (n.tags ?? []).forEach((t) => s.add(t)));
    return Array.from(s).sort();
  }, [notes]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const issueNum = issue.trim() ? Number(issue.trim()) : null;
    return notes.filter((n) => {
      if (needle) {
        const hay = `${n.title ?? ''}\n${n.body}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (tag !== 'all' && !(n.tags ?? []).includes(tag)) return false;
      if (issueNum !== null && n.issue_number !== issueNum) return false;
      return true;
    });
  }, [notes, q, tag, issue]);

  const hasFilters = q.trim() !== '' || tag !== 'all' || issue.trim() !== '';
  const clearFilters = () => {
    setQ('');
    setTag('all');
    setIssue('');
  };

  const handleCreate = async (values: NoteFormValues) => {
    setCreating(true);
    try {
      const created = await apiFetch<ApiNote>(`/repos/${owner}/${repo}/notes`, {
        method: 'POST',
        body: JSON.stringify({
          title: values.title || null,
          body: values.body,
          tags: values.tags,
          is_shared: values.is_shared,
          issue_number: values.issue_number,
          source: 'web',
        }),
      });
      await queryClient.invalidateQueries({ queryKey: queryKeys.notes.all(owner, repo) });
      toast.success('Note created');
      router.push(`/${owner}/${repo}/notes/${created.id}`);
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="bg-background">
      {/* Same header as the Specs page: no path, no extra inset (the layout pads the sides and top),
          2xl title with a muted icon, sm subtitle 4px below, 24px between sections. */}
      <div className="container mx-auto px-0 pb-6 space-y-6">
        {/* Header */}
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h1 className="flex items-center gap-2 text-2xl font-bold">
              <StickyNote className="h-6 w-6 shrink-0 text-muted-foreground" />
              <span>Notes</span>
            </h1>
            <p className="mt-1 text-sm text-muted-foreground">
              Quick, personal notes — yours plus anything shared to the workspace. Captured from the
              terminal or written here. Notes are not part of agent context.
            </p>
          </div>
        </div>

        {/* Filters — the New Note button sits at the right end of this row. */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative flex-1 min-w-[220px] max-w-md">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground h-4 w-4" />
            <Input
              placeholder="Search notes…"
              className="pl-9"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </div>
          <Select value={tag} onValueChange={setTag}>
            <SelectTrigger className="w-40">
              <SelectValue placeholder="All tags" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All tags</SelectItem>
              {allTags.map((t) => (
                <SelectItem key={t} value={t}>
                  {t}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Input
            inputMode="numeric"
            placeholder="Issue #"
            className="w-28"
            value={issue}
            onChange={(e) => setIssue(e.target.value.replace(/[^0-9]/g, ''))}
          />
          {hasFilters && (
            <Button variant="ghost" size="sm" onClick={clearFilters}>
              <X className="h-4 w-4 mr-1" />
              Clear
            </Button>
          )}
          {/* Same size as the Specs page's "New spec" button (sm, 32px tall). */}
          <Button size="sm" className="ml-auto h-8" onClick={() => setShowCreate(true)} disabled={creating}>
            <Plus className="mr-1.5 h-4 w-4" />
            New Note
          </Button>
        </div>

        {/* Error */}
        {error && !isLoading && (
          <div className="rounded-md bg-destructive/10 p-3">
            <p className="text-sm text-destructive">Could not load notes. {error.message}</p>
          </div>
        )}

        {/* Loading */}
        {isLoading && (
          <div className="space-y-2">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24 w-full" />
            ))}
          </div>
        )}

        {/* Empty */}
        {!isLoading && !error && filtered.length === 0 && (
          <Card>
            <CardContent className="flex flex-col items-center gap-2 py-16 text-center text-muted-foreground">
              <StickyNote className="h-8 w-8" />
              <p className="font-medium">{notes.length === 0 ? 'No notes yet' : 'No matching notes'}</p>
              <p className="text-sm max-w-md">
                {notes.length === 0
                  ? 'Capture a note from the terminal with the /note skill, or create one here.'
                  : 'Try clearing the filters.'}
              </p>
              {notes.length === 0 && (
                <Button className="mt-2" onClick={() => setShowCreate(true)}>
                  <Plus className="h-4 w-4 mr-2" />
                  New Note
                </Button>
              )}
            </CardContent>
          </Card>
        )}

        {/* List */}
        {!isLoading && filtered.length > 0 && (
          <div className="space-y-2">
            {filtered.map((note) => (
              <Card
                key={note.id}
                className="cursor-pointer transition-colors hover:bg-muted/50"
                onClick={() => router.push(`/${owner}/${repo}/notes/${note.id}`)}
              >
                <CardContent className="p-4 space-y-2">
                  <div className="flex items-start justify-between gap-3">
                    <h3 className="font-medium leading-tight">
                      {note.title || <span className="text-muted-foreground italic">Untitled note</span>}
                    </h3>
                    <div className="flex shrink-0 items-center gap-1.5">
                      <NoteVisibilityBadge isShared={note.is_shared} />
                    </div>
                  </div>
                  {note.body && (
                    <p className="text-sm text-muted-foreground line-clamp-2">{bodyPreview(note.body)}</p>
                  )}
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                    {(note.tags ?? []).map((t) => (
                      <Badge key={t} variant="secondary" className="text-[10px]">
                        {t}
                      </Badge>
                    ))}
                    <NoteLinks note={note} owner={owner} repo={repo} />
                  </div>
                  <p className="text-xs text-muted-foreground">
                    {note.is_mine ? 'You' : `@${note.author_username ?? 'unknown'}`}
                    {note.created_at ? ` · ${formatDate(note.created_at)}` : ''}
                  </p>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      <NoteFormDialog
        open={showCreate}
        onOpenChange={setShowCreate}
        mode="create"
        onSubmit={handleCreate}
      />
    </div>
  );
}
