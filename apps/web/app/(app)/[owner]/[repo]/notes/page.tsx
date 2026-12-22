'use client';

import { useMemo, useState } from 'react';
import Link from '@/components/app-link';
import { useParams, useRouter } from 'next/navigation';
import { useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { formatDate } from '@/lib/format-date';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Skeleton } from '@/components/ui/skeleton';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { ProjectSwitcher } from '@/components/navigation/project-switcher';
import { AssistantSlot } from '@/components/workspace/assistant-shell';
import { StickyNote, Search, Plus, Tag, ChevronDown, RotateCcw, Hash, Users, User, Layers } from 'lucide-react';
import { toast } from 'sonner';
import {
  ApiNote,
  NotesListResponse,
  NoteLinks,
  NoteVisibilityBadge,
  NoteFormDialog,
  NoteFormValues,
} from './note-shared';

// A compact plain-text preview of a markdown body for list rows.
function bodyPreview(body: string, max = 180): string {
  // Drop Markdown markers (headings, list bullets, emphasis, quotes) but keep hyphens inside words.
  const text = body
    .replace(/^\s*(?:#{1,6}|[-*+]|\d+\.|>)\s+/gm, '')
    .replace(/[*`_~]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return text.length > max ? `${text.slice(0, max)}…` : text;
}

// All / Mine / Shared — tabs under the search, like Open / Closed / All on Issues.
type Scope = 'all' | 'mine' | 'shared';

export default function NotesPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const router = useRouter();
  const queryClient = useQueryClient();

  const [q, setQ] = useState('');
  const [tag, setTag] = useState<string | null>(null);
  const [issue, setIssue] = useState('');
  const [scope, setScope] = useState<Scope>('all');
  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);

  // Fetch the full list once (own + workspace-shared) and filter client-side —
  // instant search and a complete tag universe at personal-note volume.
  const { data, isLoading, error } = useApiQuery<NotesListResponse>(
    queryKeys.notes.list(owner, repo),
    `/repos/${owner}/${repo}/notes`,
  );
  const notes = useMemo(() => data?.items ?? [], [data]);

  const allTags = useMemo(() => {
    const s = new Set<string>();
    notes.forEach((n) => (n.tags ?? []).forEach((t) => s.add(t)));
    return Array.from(s).sort();
  }, [notes]);

  const inScope = (n: ApiNote, sc: Scope) => (sc === 'mine' ? n.is_mine : sc === 'shared' ? n.is_shared : true);
  const counts = useMemo(() => ({
    all: notes.length,
    mine: notes.filter((n) => n.is_mine).length,
    shared: notes.filter((n) => n.is_shared).length,
  }), [notes]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const issueNum = issue.trim() ? Number(issue.trim()) : null;
    return notes.filter((n) => {
      if (!inScope(n, scope)) return false;
      if (needle) {
        const hay = `${n.title ?? ''}\n${n.body}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (tag && !(n.tags ?? []).includes(tag)) return false;
      if (issueNum !== null && n.issue_number !== issueNum) return false;
      return true;
    });
  }, [notes, q, tag, issue, scope]);

  const hasFilters = q.trim() !== '' || tag !== null || issue.trim() !== '';
  const clearFilters = () => {
    setQ('');
    setTag(null);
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

  const noteHref = (id: string) => `/${owner}/${repo}/notes/${id}`;

  // The filters sit in one pressed-in group (as on Issues); the one in use rises and turns indigo.
  const filterBtn = (active: boolean) => cn(
    'inline-flex h-[26px] max-w-[180px] items-center gap-1.5 rounded-[7px] px-2.5 text-[12.5px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
    active
      ? 'inset-well-thumb text-primary'
      : 'inset-well-item text-foreground/75 data-[state=open]:bg-card data-[state=open]:text-foreground',
  );
  const wellDivider = <span aria-hidden className="h-4 w-px shrink-0 bg-foreground/15" />;

  const scopeTab = (key: Scope, Icon: typeof Layers, label: string, count: number | null) => {
    const on = scope === key;
    return (
      <button
        key={key}
        type="button"
        aria-pressed={on}
        onClick={() => setScope(key)}
        className={cn(
          'relative flex shrink-0 items-center gap-1.5 whitespace-nowrap px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
          on
            ? 'font-semibold text-foreground after:absolute after:inset-x-2 after:-bottom-px after:h-0.5 after:rounded-full after:bg-primary'
            : 'font-medium text-foreground/70 hover:text-foreground',
        )}
      >
        <Icon aria-hidden className={cn('h-4 w-4', on && 'text-primary')} />
        {label}
        {count != null && (
          <span
            className={cn(
              'inline-flex h-5 min-w-[20px] items-center justify-center rounded-full px-1.5 text-[11px] font-semibold tabular-nums',
              on ? 'bg-primary/10 text-primary' : 'bg-foreground/[0.07] text-foreground/70',
            )}
          >
            {count}
          </span>
        )}
      </button>
    );
  };

  const renderRow = (note: ApiNote) => {
    const preview = note.body ? bodyPreview(note.body) : '';
    return (
      <div
        key={note.id}
        onClick={() => router.push(noteHref(note.id))}
        className="flex cursor-pointer items-start gap-3.5 border-t border-border/70 px-3 py-2.5 transition-colors first:border-t-0 hover:bg-primary/[0.04]"
      >
        <StickyNote aria-hidden className="mt-0.5 h-[18px] w-[18px] shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <Link
              href={noteHref(note.id)}
              onClick={(e) => e.stopPropagation()}
              className="min-w-0 rounded-sm text-[14px] font-semibold leading-snug text-foreground outline-none hover:text-primary hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              {note.title || <span className="font-medium italic text-muted-foreground">Untitled note</span>}
            </Link>
            {(note.tags ?? []).map((t) => (
              <button
                key={t}
                type="button"
                title={`Filter by ${t}`}
                onClick={(e) => { e.stopPropagation(); setTag(t); }}
                className="inline-flex h-[19px] shrink-0 items-center rounded-full border border-border bg-foreground/[0.04] px-2 text-[11px] font-semibold leading-none text-foreground/75 outline-none hover:border-primary/40 hover:text-primary focus-visible:ring-2 focus-visible:ring-ring"
              >
                {t}
              </button>
            ))}
          </div>
          {preview && <p className="mt-0.5 line-clamp-1 text-[12.5px] text-foreground/70">{preview}</p>}
          <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-muted-foreground">
            <span className="truncate">{note.is_mine ? 'by you' : `by ${note.author_username ?? 'unknown'}`}</span>
            {note.created_at && <span aria-hidden>·</span>}
            {note.created_at && <span className="shrink-0">{formatDate(note.created_at)}</span>}
            <NoteLinks note={note} owner={owner} repo={repo} />
          </div>
        </div>
        <span className="shrink-0 pt-0.5">
          <NoteVisibilityBadge isShared={note.is_shared} />
        </span>
      </div>
    );
  };

  return (
    // Edge to edge, like Issues: the headline, the search + filters, the tabs, then the notes
    // (which scroll on their own) with the closed Assistant strip on the right.
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {/* Headline — title, project switcher and New note. */}
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <StickyNote aria-hidden className="h-[18px] w-[18px] text-primary" />
          Notes
        </h1>
        <ProjectSwitcher owner={owner} repo={repo} tab="notes" />
        <div className="ml-auto flex items-center gap-2.5">
          <div className="inset-well inline-flex h-8 items-center rounded-[10px] p-0.5">
            <button
              type="button"
              onClick={() => setShowCreate(true)}
              disabled={creating}
              aria-haspopup="dialog"
              className="inline-flex h-[26px] items-center gap-1.5 rounded-[7px] bg-primary px-3 text-[12.5px] font-semibold text-primary-foreground shadow-[0_1px_2px_rgba(16,18,29,0.18)] outline-none transition-colors hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
            >
              <Plus aria-hidden className="h-4 w-4" />
              New note
            </button>
          </div>
        </div>
      </header>

      {/* Search on the left; the filters on the right. */}
      <div className="flex shrink-0 flex-wrap items-center gap-2 px-4 pb-2.5 pt-3">
        <div className="relative w-full min-w-[220px] max-w-[560px] flex-1">
          <Search aria-hidden className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape' && q) { e.preventDefault(); setQ(''); } }}
            placeholder="Search notes"
            aria-label="Search notes"
            className={cn('h-8 w-full pl-8 text-[13px]', q && 'pr-[86px]')}
          />
          {q && (
            <button
              type="button"
              onClick={() => setQ('')}
              aria-label="Clear search"
              className="absolute right-1.5 top-1/2 inline-flex -translate-y-1/2 items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11.5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              clear
              <kbd className="rounded-[5px] border border-b-2 border-border bg-card px-1.5 font-sans text-[10.5px] leading-[16px]">Esc</kbd>
            </button>
          )}
        </div>

        <div className="ml-auto flex flex-wrap items-center gap-2">
          {hasFilters && (
            <TooltipProvider delayDuration={200}>
              <Tooltip>
                <TooltipTrigger asChild>
                  <button
                    type="button"
                    onClick={clearFilters}
                    aria-label="Clear filters"
                    className="grid h-8 w-8 place-items-center rounded-md border border-dashed border-border text-muted-foreground outline-none transition-colors hover:border-solid hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    <RotateCcw aria-hidden className="h-4 w-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">Clear filters</TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          <div role="group" aria-label="Filters" className="inset-well inline-flex h-8 items-center gap-0.5 rounded-[10px] p-0.5">
            <DropdownMenu>
              <DropdownMenuTrigger className={filterBtn(!!tag)} aria-label={tag ? `Tag: ${tag}` : undefined}>
                <Tag aria-hidden className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{tag || 'Tag'}</span>
                <ChevronDown aria-hidden className="h-3 w-3 shrink-0 opacity-60" />
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 overflow-y-auto">
                <DropdownMenuItem className="cursor-pointer" onClick={() => setTag(null)}>
                  All tags
                </DropdownMenuItem>
                {allTags.length > 0 && <DropdownMenuSeparator />}
                {allTags.map((t) => (
                  <DropdownMenuItem
                    key={t}
                    className={cn('cursor-pointer', tag === t && 'font-semibold')}
                    onClick={() => setTag(t)}
                  >
                    {t}
                  </DropdownMenuItem>
                ))}
                {allTags.length === 0 && (
                  <p className="px-2 py-1.5 text-[12px] text-muted-foreground">No tags yet</p>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
            {wellDivider}
            <label className={cn(filterBtn(!!issue), 'cursor-text')}>
              <Hash aria-hidden className="h-3.5 w-3.5 shrink-0" />
              <input
                inputMode="numeric"
                placeholder="Issue"
                aria-label="Filter by issue number"
                value={issue}
                onChange={(e) => setIssue(e.target.value.replace(/[^0-9]/g, ''))}
                className="w-12 bg-transparent text-[12.5px] font-medium outline-none placeholder:text-foreground/75"
              />
            </label>
          </div>
        </div>
      </div>

      {/* All / Mine / Shared */}
      <div role="group" aria-label="Show notes" className="flex h-[42px] shrink-0 items-stretch gap-0.5 overflow-x-auto border-b border-border px-3">
        {scopeTab('all', Layers, 'All', data ? counts.all : null)}
        {scopeTab('mine', User, 'Mine', data ? counts.mine : null)}
        {scopeTab('shared', Users, 'Shared', data ? counts.shared : null)}
      </div>

      <div className="flex min-h-0 flex-1">
        <div className="relative min-w-0 flex-1 overflow-y-auto px-4 pb-4 pt-3">
          <p className="mb-3 text-[12.5px] text-muted-foreground">
            Quick, personal notes — yours plus anything shared to the workspace. Captured from the terminal
            or written here. Notes are not part of agent context.
          </p>

          {error && !isLoading && (
            <p role="alert" className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
              Could not load notes. {error.message}
            </p>
          )}

          {isLoading ? (
            <div className="overflow-hidden rounded-xl border border-border">
              {Array.from({ length: 6 }).map((_, i) => (
                <Skeleton key={i} className="h-[68px] w-full rounded-none border-t border-border/70 first:border-t-0" />
              ))}
            </div>
          ) : error ? null : filtered.length === 0 ? (
            <div className="rounded-xl border border-border py-16 text-center">
              <StickyNote aria-hidden className="mx-auto mb-4 h-12 w-12 text-muted-foreground" />
              <h2 className="mb-1 text-lg font-semibold">{notes.length === 0 ? 'No notes yet' : 'No notes found'}</h2>
              <p className="mx-auto mb-4 max-w-md text-sm text-muted-foreground">
                {notes.length === 0
                  ? 'Capture a note from the terminal with the /note skill, or create one here.'
                  : hasFilters
                  ? 'Try adjusting your filters or search query.'
                  : scope === 'mine'
                  ? 'You have no notes of your own here yet.'
                  : 'Nothing has been shared to the workspace yet.'}
              </p>
              {notes.length === 0 && (
                <Button onClick={() => setShowCreate(true)} disabled={creating}>
                  <Plus className="mr-2 h-4 w-4" />
                  Create a note
                </Button>
              )}
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-border">
              {filtered.map(renderRow)}
            </div>
          )}
        </div>
        {/* The Assistant: a slim strip, or (once opened) the pane — in this row, below the tabs. */}
        <AssistantSlot />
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
