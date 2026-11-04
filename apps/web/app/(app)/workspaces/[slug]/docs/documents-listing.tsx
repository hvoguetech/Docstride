'use client';

/**
 * Documents listing (Ramanaos Redesign) — the workspace Documents browse surface: all docs in
 * most-recently-edited order with a filter bar (search · reviewer · sort) and rich rows
 * (Name + category · N comments · Status · Owner · Updated). Renders both the `table` and `cards`
 * browse modes; the `tree` mode stays in workspace-docs-explorer.
 *
 * (Hover preview currently switched off — see HOVER_PREVIEW_ENABLED.) Hovering a row can open a
 * scrollable content preview (hover card) so you can skim a document without
 * opening it. Data comes from GET /workspaces/{slug}/documents/listing (owner, comment
 * count, reviewers and a derived status joined server-side).
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { relativeTime } from '@/lib/relative-time';
import { renderMarkdown } from '@/lib/render-markdown';
import { cn } from '@/lib/utils';
import { Input } from '@/components/ui/input';
import { toast } from 'sonner';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import {
  Loader2, FileText, BookOpen, Compass, Search, ChevronDown, ArrowUpDown, Flag, UserCheck, RotateCcw,
  MessageSquare, Check, X,
} from 'lucide-react';

interface Reviewer { username: string; status: string }
/** A workspace-defined document stage; `phase` is the built-in phase it belongs to. */
interface Stage { key: string; name: string; color: string; phase: string }
interface DocRow {
  id: string;
  title: string;
  updated_at: string;
  status: 'draft' | 'in_review' | 'approved' | 'indexed' | string;
  category_name?: string | null;
  category_slug?: string | null;
  owner_username?: string | null;
  owner_avatar_url?: string | null;
  comment_count: number;
  reviewers: Reviewer[];
  parse_status?: string | null;   // set = uploaded knowledge; null = authored spec (atlas #654)
  stage?: Stage | null;           // lifecycle stage (custom, per workspace)
}
interface ListingResponse { documents: DocRow[]; total: number; waiting_on_me: number }
interface Member { username: string; email?: string | null; role?: string }

const STATUS_META: Record<string, { label: string; dot: string; badge: string }> = {
  draft:     { label: 'Draft',     dot: 'bg-muted-foreground', badge: 'pill-muted' },
  in_review: { label: 'In review', dot: 'bg-warning',          badge: 'pill-warn' },
  approved:  { label: 'Approved',  dot: 'bg-success',          badge: 'pill-ok' },
  indexed:   { label: 'Indexed',   dot: 'bg-info',             badge: 'pill-info' },
};
const statusMeta = (s: string) => STATUS_META[s] ?? STATUS_META.draft;

const PHASE_LABEL: Record<string, string> = {
  editing: 'Editing', review: 'Review', rework: 'Rework', approved: 'Approved for build',
  building: 'Building', done: 'Done',
};

/** The document's stage as a coloured dot + name; falls back to the derived status. */
function StageCell({ d }: { d: DocRow }) {
  if (d.stage) {
    return (
      <span className="flex min-w-0 items-center gap-2" title={`${d.stage.name} · ${PHASE_LABEL[d.stage.phase] ?? d.stage.phase} phase`}>
        <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: d.stage.color }} />
        <span className="truncate text-[12.5px] text-foreground/75">{d.stage.name}</span>
      </span>
    );
  }
  const st = statusMeta(d.status);
  return (
    <span className="flex items-center gap-2">
      <span className={cn('h-1.5 w-1.5 rounded-full', st.dot)} />
      <span className="text-[12.5px] text-foreground/70">{st.label}</span>
    </span>
  );
}

function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.replace(/[^a-zA-Z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}
function categoryIcon(slug?: string | null) {
  const s = (slug || '').toLowerCase();
  if (s.includes('research')) return BookOpen;
  if (s.includes('decision')) return Compass;
  return FileText;
}

// Owner avatars use the theme palette (they follow the accent picker): you in the primary colour,
// everyone else in its light tint — the same as the avatars in the document header.
function OwnerAvatar({ username, me, size = 24 }: { username?: string | null; me?: string | null; size?: number }) {
  const label = initials(username);
  return (
    <span
      title={username || undefined}
      style={{ width: size, height: size }}
      className={cn('inline-flex shrink-0 items-center justify-center rounded-full text-[9.5px] font-semibold',
        !username ? 'bg-muted text-muted-foreground'
          // Dark mode: the tint + a primary ring (solid primary can't hold 4.5:1 for tiny initials in every palette).
          : username === me ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary' : 'bg-accent text-accent-foreground')}
    >
      {label}
    </span>
  );
}

type SortKey = 'updated' | 'name';

// ── Hover preview ─────────────────────────────────────────────────────────────
// Switched off for now (product call): hovering a row no longer pops the preview card. Flip back to
// `true` to restore it — everything below stays wired.
const HOVER_PREVIEW_ENABLED = false;

interface PreviewState { id: string; title: string; anchor: DOMRect }
interface PreviewData { loading: boolean; title?: string; html?: string; error?: string }

function useDocPreview(slug: string) {
  const [preview, setPreview] = useState<PreviewState | null>(null);
  const [cache, setCache] = useState<Record<string, PreviewData>>({});
  const openTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimers = () => {
    if (openTimer.current) { clearTimeout(openTimer.current); openTimer.current = null; }
    if (closeTimer.current) { clearTimeout(closeTimer.current); closeTimer.current = null; }
  };

  const fetchDoc = (id: string) => {
    setCache((c) => (c[id] ? c : { ...c, [id]: { loading: true } }));
    apiFetch<{ title: string; current_revision?: { content_html?: string; content_text?: string } }>(
      `/workspaces/${slug}/documents/${id}`,
    )
      .then((d) => {
        const md = d.current_revision?.content_text?.trim();
        const rawHtml = d.current_revision?.content_html?.trim();
        const html = md ? renderMarkdown(md) : (rawHtml || '');
        setCache((c) => ({ ...c, [id]: { loading: false, title: d.title, html } }));
      })
      .catch((e: any) => setCache((c) => ({ ...c, [id]: { loading: false, error: e?.message || 'Could not load preview' } })));
  };

  const onEnterRow = (id: string, title: string) => (e: React.MouseEvent) => {
    if (!HOVER_PREVIEW_ENABLED) return;
    const anchor = (e.currentTarget as HTMLElement).getBoundingClientRect();
    clearTimers();
    openTimer.current = setTimeout(() => {
      setPreview({ id, title, anchor });
      if (!cache[id]) fetchDoc(id);
    }, 350);
  };
  const onLeaveRow = () => {
    if (openTimer.current) { clearTimeout(openTimer.current); openTimer.current = null; }
    closeTimer.current = setTimeout(() => setPreview(null), 220);
  };
  const onEnterCard = () => { if (closeTimer.current) { clearTimeout(closeTimer.current); closeTimer.current = null; } };
  const onLeaveCard = () => { closeTimer.current = setTimeout(() => setPreview(null), 180); };

  useEffect(() => () => clearTimers(), []);

  const node = preview ? (
    <DocPreviewCard state={preview} data={cache[preview.id]} onEnter={onEnterCard} onLeave={onLeaveCard} />
  ) : null;

  return { onEnterRow, onLeaveRow, node };
}

function DocPreviewCard({ state, data, onEnter, onLeave }: {
  state: PreviewState; data?: PreviewData; onEnter: () => void; onLeave: () => void;
}) {
  // Dock the preview to the RIGHT of the main content area, spanning most of its height —
  // a stable side panel rather than a card that chases the hovered row. Align to <main> when
  // present so it lines up with the list; fall back to the viewport edges.
  const W = 440, MARGIN = 20;
  const main = typeof document !== 'undefined' ? document.querySelector('main') : null;
  const m = main?.getBoundingClientRect();
  const top = m ? Math.max(m.top + 16, 16) : 88;
  const bottom = m ? Math.max(window.innerHeight - m.bottom + 16, 16) : MARGIN;
  const right = m ? Math.max(window.innerWidth - m.right + MARGIN, MARGIN) : MARGIN;

  return createPortal(
    <div
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
      style={{ position: 'fixed', top, bottom, right, width: W, zIndex: 60 }}
      className="flex flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-panel"
    >
      <div className="flex-none border-b border-border px-6 py-4">
        <div className="truncate text-[15px] font-semibold tracking-tight">{data?.title || state.title}</div>
        <div className="mt-0.5 text-[11.5px] text-muted-foreground">Preview · hover to scroll, click to open</div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-8 py-6">
        {!data || data.loading ? (
          <div className="flex items-center gap-2 py-10 text-[13px] text-muted-foreground">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading preview…
          </div>
        ) : data.error ? (
          <div className="py-8 text-[13px] text-destructive">{data.error}</div>
        ) : data.html ? (
          <article className="prose prose-sm max-w-none dark:prose-invert text-[13px] leading-relaxed prose-headings:mt-4 prose-headings:mb-2 prose-p:my-2 prose-li:my-1 prose-pre:text-[12px]"
            dangerouslySetInnerHTML={{ __html: data.html }} />
        ) : (
          <div className="py-8 text-[13px] text-muted-foreground">No content yet — this document is still a draft.</div>
        )}
      </div>
    </div>,
    document.body,
  );
}

export function DocumentsListing({
  slug, view, onOpen, onMeta,
}: {
  slug: string;
  view: 'table' | 'cards' | 'board';
  onOpen: (id: string) => void;
  onMeta?: (m: { total: number }) => void;
}) {
  const { data, loading, refetch } = useApi<ListingResponse>(`/workspaces/${slug}/documents/listing`);
  const { data: stagesData } = useApi<Stage[]>(`/workspaces/${slug}/document-stages`);
  const stages = useMemo(() => stagesData ?? [], [stagesData]);
  const { user } = useCurrentUser();
  const me = user?.username ?? null;

  const [members, setMembers] = useState<Member[]>([]);

  // Filters
  const [q, setQ] = useState('');
  const [reviewer, setReviewer] = useState<string>('');            // '' = any reviewer
  const [stageFilter, setStageFilter] = useState<string>('');      // '' = any stage
  const [sort, setSort] = useState<SortKey>('updated');

  const preview = useDocPreview(slug);

  useEffect(() => {
    let cancelled = false;
    apiFetch<Member[]>(`/workspaces/${slug}/members`)
      .then((m) => { if (!cancelled) setMembers(Array.isArray(m) ? m : []); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
  }, [slug]);

  const docs = useMemo(() => data?.documents ?? [], [data]);

  useEffect(() => {
    if (data && onMeta) onMeta({ total: data.total });
  }, [data, onMeta]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let rows = docs.filter((d) => {
      if (needle) {
        const hay = `${d.title} ${d.category_name ?? ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (reviewer && !d.reviewers.some((r) => r.username === reviewer)) return false;
      if (stageFilter && d.stage?.key !== stageFilter) return false;
      return true;
    });
    rows = [...rows].sort((a, b) => {
      if (sort === 'name') return a.title.localeCompare(b.title);
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    });
    return rows;
  }, [docs, q, reviewer, stageFilter, sort]);

  const anyFilter = !!(q || reviewer || stageFilter);
  const clearFilters = () => { setQ(''); setReviewer(''); setStageFilter(''); };

  // Board: drop a card on another stage. Same-phase moves are free; a move into another phase runs
  // that lifecycle step (submit / approve / request changes …) on the server with its gates — the
  // API refuses skipped steps and agent/key approvals and says why.
  const [moving, setMoving] = useState<string | null>(null);
  const moveTo = async (docId: string, stage: Stage) => {
    const doc = docs.find((d) => d.id === docId);
    if (!doc || doc.stage?.key === stage.key) return;
    setMoving(docId);
    try {
      await apiFetch(`/workspaces/${slug}/documents/${docId}/stage`, { method: 'PUT', body: JSON.stringify({ stage_key: stage.key }) });
      toast.success(`Moved to ${stage.name}`);
      refetch();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not move the document');
    } finally {
      setMoving(null);
    }
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {/* ── Filter bar: search on the left; filter and sort as compact icon buttons on the right ── */}
      <TooltipProvider delayDuration={200}>
        <div className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-3">
          {/* Search grows with the page (up to 480px), but never squeezes the filter / sort buttons. While
              it has text it shows a "clear Esc" hint — press Esc (or click the hint) to empty it. */}
          <div className="relative w-full min-w-[220px] max-w-[480px] flex-1">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Escape' && q) { e.preventDefault(); setQ(''); } }}
              placeholder="Search documents"
              aria-label="Search documents"
              aria-keyshortcuts={q ? 'Escape' : undefined}
              className={cn('h-8 w-full pl-8 text-[13px]', q && 'pr-[86px]')}
            />
            {q && (
              <button type="button" onClick={() => setQ('')} aria-label="Clear search"
                className="absolute right-1.5 top-1/2 inline-flex -translate-y-1/2 items-center gap-1.5 rounded-md px-1.5 py-0.5 text-[11.5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                clear
                <kbd className="rounded-[5px] border border-b-2 border-border bg-card px-1.5 font-sans text-[10.5px] leading-[16px]">Esc</kbd>
              </button>
            )}
          </div>

          <div className="ml-auto flex items-center gap-2">
            {/* Reset (icon) — sits with the filter / sort buttons it resets; only while something is changed. */}
            {(reviewer || stageFilter || sort !== 'updated') && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <button type="button" onClick={() => { setReviewer(''); setStageFilter(''); setSort('updated'); }}
                    aria-label="Reset filters and sort"
                    className="grid h-8 w-8 place-items-center rounded-md border border-dashed border-border text-muted-foreground outline-none transition-colors hover:border-solid hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                    <RotateCcw aria-hidden className="h-4 w-4" />
                  </button>
                </TooltipTrigger>
                <TooltipContent side="bottom">Reset filters and sort</TooltipContent>
              </Tooltip>
            )}
            <ReviewerMenu members={members} me={me} value={reviewer} onChange={setReviewer} />
            {stages.length > 0 && <StageMenu stages={stages} value={stageFilter} onChange={setStageFilter} />}
            <SortMenu value={sort} onChange={setSort} />
          </div>
        </div>
      </TooltipProvider>

      {/* ── Body ────────────────────────────────────────────────── */}
      {loading ? (
        <div className="flex flex-1 items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
      ) : !docs.length ? (
        <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">No documents yet.</div>
      ) : !filtered.length ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-2 text-sm text-muted-foreground">
          <span>No documents match these filters.</span>
          {anyFilter && <button onClick={clearFilters} className="text-primary hover:underline">Clear filters</button>}
        </div>
      ) : view === 'table' ? (
        // Full width of the page (16px gutters, aligned with the header and filter bar); the Name column
        // takes all the extra space — Stage / Owner / Updated keep fixed widths.
        <div className="min-h-0 flex-1 overflow-y-auto bg-card px-4 py-4">
          <div className="w-full">
            <div className="flex items-center gap-3.5 px-3 pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">
              <span className="w-[17px] shrink-0" />
              <span className="flex-1">Name</span>
              <span className="w-[140px] shrink-0">Stage</span>
              <span className="w-[72px] shrink-0">Owner</span>
              <span className="w-[86px] shrink-0 text-right">Updated</span>
            </div>
            <div className="overflow-hidden rounded-xl border border-border">
              {filtered.map((d, i) => {
                const Icon = categoryIcon(d.category_slug);
                const t = relativeTime(d.updated_at);
                const sub = [d.category_name, d.comment_count ? `${d.comment_count} comment${d.comment_count === 1 ? '' : 's'}` : null]
                  .filter(Boolean).join(' · ');
                return (
                  <button
                    key={d.id}
                    onClick={() => onOpen(d.id)}
                    onMouseEnter={preview.onEnterRow(d.id, d.title || 'Untitled')}
                    onMouseLeave={preview.onLeaveRow}
                    className={cn(
                      'flex w-full items-center gap-3.5 px-3 py-3 text-left transition-colors hover:bg-primary/[0.04]',
                      i > 0 && 'border-t border-border/70',
                    )}
                  >
                    <Icon className="h-[17px] w-[17px] shrink-0 text-primary/70" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[14px] font-medium text-foreground">{d.title || 'Untitled'}</span>
                      {sub && <span className="mt-0.5 block truncate text-[12px] text-muted-foreground">{sub}</span>}
                    </span>
                    <span className="w-[140px] shrink-0"><StageCell d={d} /></span>
                    <span className="w-[72px] shrink-0"><OwnerAvatar username={d.owner_username} me={me} /></span>
                    <span className="w-[86px] shrink-0 text-right text-[12.5px] text-muted-foreground" title={t.abs}>{t.rel}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      ) : view === 'board' ? (
        <StageBoard stages={stages} docs={filtered} moving={moving} onOpen={onOpen} onMove={moveTo} me={me} />
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto bg-card px-4 py-4">
          <div className="grid gap-3.5 [grid-template-columns:repeat(auto-fill,minmax(276px,1fr))]">
            {filtered.map((d) => {
              const Icon = categoryIcon(d.category_slug);
              const st = statusMeta(d.status);
              const t = relativeTime(d.updated_at);
              return (
                <button
                  key={d.id}
                  onClick={() => onOpen(d.id)}
                  onMouseEnter={preview.onEnterRow(d.id, d.title || 'Untitled')}
                  onMouseLeave={preview.onLeaveRow}
                  className="flex flex-col gap-2.5 rounded-[13px] border border-border bg-card p-4 text-left transition-shadow hover:shadow-md"
                >
                  <div className="flex items-center gap-2">
                    <Icon className="h-[15px] w-[15px] shrink-0 text-primary" />
                    <span className="flex-1 truncate text-[14px] font-semibold">{d.title || 'Untitled'}</span>
                    {d.stage
                      ? <span className="pill pill-muted"><span className="dot" style={{ background: d.stage.color }} />{d.stage.name}</span>
                      : <span className={cn('pill', st.badge)}><span className="dot" />{st.label}</span>}
                  </div>
                  {d.category_name && <div className="text-[12px] text-muted-foreground">{d.category_name}</div>}
                  <div className="mt-1 flex items-center gap-2 border-t border-border/60 pt-2.5">
                    <OwnerAvatar username={d.owner_username} me={me} size={22} />
                    <span className="text-[11.5px] text-muted-foreground" title={t.abs}>{t.rel}</span>
                    {d.comment_count > 0 && (
                      <span className="ml-auto flex items-center gap-1 text-[11.5px] text-muted-foreground">
                        <MessageSquare className="h-3 w-3" />{d.comment_count}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {preview.node}
    </div>
  );
}

// Searchable reviewer picker — "Me" pinned first, then workspace members (typeahead over
// username/email), matching the share/grant combobox pattern.
const ICON_BTN = 'relative grid h-8 w-8 place-items-center rounded-md border text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring';

/** An icon button that opens a small menu; turns indigo (with a marker) while its filter is on. The
 *  tooltip is also its accessible name. */
function IconMenu({ label, icon: Icon, active, marker, open, onOpenChange, width = 240, children }: {
  label: string; icon: typeof Search; active?: boolean; marker?: ReactNode;
  open: boolean; onOpenChange: (o: boolean) => void; width?: number; children: ReactNode;
}) {
  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <button type="button" aria-label={label}
              className={cn(ICON_BTN, active ? 'border-primary/40 bg-primary/10 text-primary hover:bg-primary/15 hover:text-primary' : 'bg-background')}>
              <Icon aria-hidden className="h-4 w-4" />
              {active && marker}
            </button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="bottom">{label}</TooltipContent>
      </Tooltip>
      <PopoverContent align="end" className="p-0" style={{ width }}>{children}</PopoverContent>
    </Popover>
  );
}
const MENU_HEADING = 'px-3 pb-1 pt-2.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground';

/** Reviewer filter (icon button) — searchable list of people. */
function ReviewerMenu({ members, me, value, onChange }: {
  members: Member[]; me: string | null; value: string; onChange: (v: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const people = useMemo(() => members
    .filter((m) => m.username !== me)
    .filter((m) => !q || m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))
    .slice(0, 20), [members, me, q]);
  const pick = (v: string) => { onChange(v); setOpen(false); };
  const label = value ? `Reviewer: ${value === me ? 'Me' : value}` : 'Reviewer';
  return (
    <IconMenu label={label} icon={UserCheck} active={!!value} open={open}
      onOpenChange={(o) => { setOpen(o); if (!o) setQuery(''); }}
      marker={<span aria-hidden className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full bg-primary ring-2 ring-card" />}>
      <div className={MENU_HEADING}>Reviewer</div>
      <div className="px-2 pb-1">
        <Input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search people" aria-label="Search people" className="h-8 text-[13px]" />
      </div>
      <div className="max-h-[260px] overflow-y-auto py-1">
        <FilterOption label="Any reviewer" active={!value} onClick={() => pick('')} />
        {me && <FilterOption label="Me" sub={me} active={value === me} onClick={() => pick(me)} />}
        {people.map((m) => (
          <FilterOption key={m.username} label={m.username} sub={m.email || undefined} active={value === m.username} onClick={() => pick(m.username)} />
        ))}
        {q && people.length === 0 && <div className="px-3 py-2 text-[12.5px] text-muted-foreground">No people found.</div>}
      </div>
    </IconMenu>
  );
}

/** Stage filter (icon button) — the workspace's stages with their colours. */
function StageMenu({ stages, value, onChange }: { stages: Stage[]; value: string; onChange: (v: string) => void }) {
  const [open, setOpen] = useState(false);
  const current = stages.find((st) => st.key === value);
  const pick = (v: string) => { onChange(v); setOpen(false); };
  return (
    <IconMenu label={current ? `Stage: ${current.name}` : 'Stage'} icon={Flag} active={!!current} open={open} onOpenChange={setOpen} width={220}
      marker={<span aria-hidden className="absolute -right-1 -top-1 h-2.5 w-2.5 rounded-full ring-2 ring-card" style={{ background: current?.color }} />}>
      <div className={MENU_HEADING}>Stage</div>
      <div className="max-h-[300px] overflow-y-auto pb-1">
        <FilterOption label="Any stage" active={!value} onClick={() => pick('')} />
        {stages.map((st) => (
          <FilterOption key={st.key} label={st.name} dot={st.color} active={value === st.key} onClick={() => pick(st.key)} />
        ))}
      </div>
    </IconMenu>
  );
}

/** Sort (icon button) — Last updated / Name A–Z. */
function SortMenu({ value, onChange }: { value: SortKey; onChange: (v: SortKey) => void }) {
  const [open, setOpen] = useState(false);
  const current = value === 'name' ? 'Name A–Z' : 'Last updated';
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <Tooltip>
        <TooltipTrigger asChild>
          <PopoverTrigger asChild>
            <button type="button" aria-label={`Sort: ${current}`} className={cn(ICON_BTN, 'bg-background')}>
              <ArrowUpDown aria-hidden className="h-4 w-4" />
            </button>
          </PopoverTrigger>
        </TooltipTrigger>
        <TooltipContent side="bottom">Sort: {current}</TooltipContent>
      </Tooltip>
      <PopoverContent align="end" className="w-[190px] p-0 py-1">
        <div className="px-3 pb-1 pt-1.5 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground">Sort by</div>
        <FilterOption label="Last updated" active={value === 'updated'} onClick={() => { onChange('updated'); setOpen(false); }} />
        <FilterOption label="Name A–Z" active={value === 'name'} onClick={() => { onChange('name'); setOpen(false); }} />
      </PopoverContent>
    </Popover>
  );
}

function FilterOption({ label, sub, dot, active, onClick }: { label: string; sub?: string; dot?: string; active?: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={!!active}
      className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px] outline-none transition-colors hover:bg-muted/60 focus-visible:bg-muted/60"
    >
      {dot && <span aria-hidden className="h-2 w-2 shrink-0 rounded-full" style={{ background: dot }} />}
      <span className="flex-1 truncate">
        <span className="font-medium">{label}</span>
        {sub && <span className="ml-1.5 text-[11.5px] text-muted-foreground">{sub}</span>}
      </span>
      {active && <Check className="h-3.5 w-3.5 text-primary" />}
    </button>
  );
}


// ── Board view: one column per stage (like an issue board) ─────────────────────────

function StageBoard({
  stages, docs, moving, onOpen, onMove, me,
}: {
  me?: string | null;
  stages: Stage[];
  docs: DocRow[];
  moving: string | null;
  onOpen: (id: string) => void;
  onMove: (docId: string, stage: Stage) => void;
}) {
  const [over, setOver] = useState<string | null>(null);
  const byStage = useMemo(() => {
    const m: Record<string, DocRow[]> = {};
    for (const st of stages) m[st.key] = [];
    for (const d of docs) if (d.stage && m[d.stage.key]) m[d.stage.key].push(d);
    return m;
  }, [stages, docs]);

  if (!stages.length) {
    return <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">No stages defined for this workspace.</div>;
  }
  return (
    <div className="min-h-0 flex-1 overflow-x-auto overflow-y-hidden bg-muted/20 px-4 py-4">
      <div className="flex h-full gap-3">
        {stages.map((st, i) => {
          const items = byStage[st.key] ?? [];
          const phaseStart = i === 0 || stages[i - 1].phase !== st.phase;
          return (
            <div key={st.key} className="flex h-full w-[264px] shrink-0 flex-col">
              <div className="h-4 px-1 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">
                {phaseStart ? (PHASE_LABEL[st.phase] ?? st.phase) : ''}
              </div>
              <div
                onDragOver={(e) => { e.preventDefault(); setOver(st.key); }}
                onDragLeave={() => setOver((o) => (o === st.key ? null : o))}
                onDrop={(e) => {
                  e.preventDefault();
                  const id = e.dataTransfer.getData('text/plain');
                  setOver(null);
                  if (id) onMove(id, st);
                }}
                className={cn('flex min-h-0 flex-1 flex-col rounded-xl border bg-card transition-colors',
                  over === st.key && 'border-primary/60 bg-primary/[0.03]')}
              >
                <div className="flex items-center gap-2 border-b border-border/70 px-3 py-2">
                  <span className="h-2 w-2 rounded-full" style={{ background: st.color }} />
                  <span className="flex-1 truncate text-[13px] font-semibold">{st.name}</span>
                  <span className="text-[11.5px] text-muted-foreground">{items.length}</span>
                </div>
                <div className="min-h-0 flex-1 space-y-2 overflow-y-auto p-2">
                  {items.map((d) => {
                    const Icon = categoryIcon(d.category_slug);
                    const t = relativeTime(d.updated_at);
                    return (
                      <button
                        key={d.id}
                        draggable
                        onDragStart={(e) => { e.dataTransfer.setData('text/plain', d.id); }}
                        onDragEnd={() => setOver(null)}
                        onClick={() => onOpen(d.id)}
                        className={cn('block w-full rounded-lg border border-border bg-background p-2.5 text-left transition-shadow hover:shadow-sm',
                          moving === d.id && 'opacity-60')}
                      >
                        <div className="flex items-start gap-2">
                          <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0 text-primary/70" />
                          <span className="line-clamp-2 text-[13px] font-medium">{d.title || 'Untitled'}</span>
                        </div>
                        <div className="mt-2 flex items-center gap-2">
                          <OwnerAvatar username={d.owner_username} me={me} size={18} />
                          <span className="text-[11px] text-foreground/70" title={t.abs}>{t.rel}</span>
                          {d.comment_count > 0 && (
                            <span className="ml-auto flex items-center gap-1 text-[11px] text-muted-foreground">
                              <MessageSquare className="h-3 w-3" />{d.comment_count}
                            </span>
                          )}
                        </div>
                      </button>
                    );
                  })}
                  {!items.length && <div className="px-1 py-3 text-center text-[11.5px] text-muted-foreground/70">Nothing here</div>}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
