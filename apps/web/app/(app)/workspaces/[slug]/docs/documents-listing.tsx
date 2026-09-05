'use client';

/**
 * Documents listing (Ramanaos Redesign) — the workspace Documents browse surface: all docs in
 * most-recently-edited order with a filter bar (search · product · reviewer · sort) and rich rows
 * (Name + category · N comments · Status · Owner · Updated). Renders both the `table` and `cards`
 * browse modes; the `tree` mode stays in workspace-docs-explorer.
 *
 * Hovering a row opens a scrollable content preview (hover card) so you can skim a document without
 * opening it. Data comes from GET /workspaces/{slug}/documents/listing (owner, product, comment
 * count, reviewers and a derived status joined server-side).
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { relativeTime } from '@/lib/relative-time';
import { renderMarkdown } from '@/lib/render-markdown';
import { cn } from '@/lib/utils';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Loader2, FileText, BookOpen, Compass, Search, ChevronDown, ArrowUpDown,
  MessageSquare, Check, X, UserCheck,
} from 'lucide-react';

interface Reviewer { username: string; status: string }
interface DocRow {
  id: string;
  title: string;
  updated_at: string;
  status: 'draft' | 'in_review' | 'approved' | 'indexed' | string;
  category_name?: string | null;
  category_slug?: string | null;
  product_id?: string | null;
  product_name?: string | null;
  owner_username?: string | null;
  owner_avatar_url?: string | null;
  comment_count: number;
  reviewers: Reviewer[];
}
interface ListingResponse { documents: DocRow[]; total: number; waiting_on_me: number }
interface Product { id: string; name: string }
interface Member { username: string; email?: string | null; role?: string }

const STATUS_META: Record<string, { label: string; dot: string; badge: string }> = {
  draft:     { label: 'Draft',     dot: 'bg-muted-foreground', badge: 'pill-muted' },
  in_review: { label: 'In review', dot: 'bg-warning',          badge: 'pill-warn' },
  approved:  { label: 'Approved',  dot: 'bg-success',          badge: 'pill-ok' },
  indexed:   { label: 'Indexed',   dot: 'bg-info',             badge: 'pill-info' },
};
const statusMeta = (s: string) => STATUS_META[s] ?? STATUS_META.draft;

// Deterministic avatar tint from a username (design gives each owner a distinct chip color).
const AVATAR_COLORS = ['#4F46E5', '#0F766E', '#7C3AED', '#B45309', '#BE123C', '#2563EB', '#047857'];
function avatarColor(name: string) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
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

function OwnerAvatar({ username, size = 24 }: { username?: string | null; size?: number }) {
  const label = initials(username);
  return (
    <span
      title={username || undefined}
      style={{ width: size, height: size, background: username ? avatarColor(username) : 'var(--muted)' }}
      className="inline-flex shrink-0 items-center justify-center rounded-full text-[9.5px] font-semibold text-white"
    >
      {label}
    </span>
  );
}

type SortKey = 'updated' | 'name';

// ── Hover preview ─────────────────────────────────────────────────────────────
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
  view: 'table' | 'cards';
  onOpen: (id: string) => void;
  onMeta?: (m: { total: number }) => void;
}) {
  const { data, loading } = useApi<ListingResponse>(`/workspaces/${slug}/documents/listing`);
  const { user } = useCurrentUser();
  const me = user?.username ?? null;

  const [products, setProducts] = useState<Product[]>([]);
  const [members, setMembers] = useState<Member[]>([]);

  // Filters
  const [q, setQ] = useState('');
  const [productId, setProductId] = useState<string>('');          // '' = all products
  const [reviewer, setReviewer] = useState<string>('');            // '' = any reviewer
  const [sort, setSort] = useState<SortKey>('updated');

  const preview = useDocPreview(slug);

  useEffect(() => {
    let cancelled = false;
    apiFetch<Product[]>(`/workspaces/${slug}/products`)
      .then((p) => { if (!cancelled) setProducts(Array.isArray(p) ? p : []); })
      .catch(() => { if (!cancelled) setProducts([]); });
    apiFetch<Member[]>(`/workspaces/${slug}/members`)
      .then((m) => { if (!cancelled) setMembers(Array.isArray(m) ? m : []); })
      .catch(() => { if (!cancelled) setMembers([]); });
    return () => { cancelled = true; };
  }, [slug]);

  useEffect(() => {
    if (data && onMeta) onMeta({ total: data.total });
  }, [data, onMeta]);

  const docs = data?.documents ?? [];

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    let rows = docs.filter((d) => {
      if (needle) {
        const hay = `${d.title} ${d.category_name ?? ''}`.toLowerCase();
        if (!hay.includes(needle)) return false;
      }
      if (productId && d.product_id !== productId) return false;
      if (reviewer && !d.reviewers.some((r) => r.username === reviewer)) return false;
      return true;
    });
    rows = [...rows].sort((a, b) => {
      if (sort === 'name') return a.title.localeCompare(b.title);
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    });
    return rows;
  }, [docs, q, productId, reviewer, sort]);

  const anyFilter = !!(q || productId || reviewer);
  const clearFilters = () => { setQ(''); setProductId(''); setReviewer(''); };

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-card">
      {/* ── Filter bar ─────────────────────────────────────────── */}
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-8 py-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search documents"
            className="h-8 w-[220px] pl-8 text-[13px]"
          />
        </div>

        {/* Product filter */}
        <div className="relative">
          <select
            value={productId}
            onChange={(e) => setProductId(e.target.value)}
            aria-label="Filter by product"
            className={cn(
              'h-8 appearance-none rounded-md border bg-background pl-3 pr-7 text-[13px]',
              productId ? 'border-primary/40 text-foreground' : 'text-muted-foreground',
            )}
          >
            <option value="">All products</option>
            {products.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        </div>

        {/* Reviewer filter (searchable) */}
        <ReviewerFilter members={members} me={me} value={reviewer} onChange={setReviewer} />

        {anyFilter && (
          <button onClick={clearFilters} className="inline-flex h-8 items-center gap-1 px-2 text-[12.5px] text-muted-foreground hover:text-foreground">
            <X className="h-3.5 w-3.5" /> Clear
          </button>
        )}

        {/* Sort */}
        <div className="relative ml-auto">
          <ArrowUpDown className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as SortKey)}
            aria-label="Sort documents"
            className="h-8 appearance-none rounded-md border bg-background pl-8 pr-7 text-[13px] text-muted-foreground"
          >
            <option value="updated">Last updated</option>
            <option value="name">Name A–Z</option>
          </select>
          <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
        </div>
      </div>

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
        <div className="min-h-0 flex-1 overflow-y-auto bg-card px-5 py-5">
          <div className="mx-auto max-w-[1180px]">
            <div className="flex items-center gap-3.5 px-3 pb-2 text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground/80">
              <span className="w-[17px] shrink-0" />
              <span className="flex-1">Name</span>
              <span className="w-[118px] shrink-0">Status</span>
              <span className="w-[72px] shrink-0">Owner</span>
              <span className="w-[86px] shrink-0 text-right">Updated</span>
            </div>
            <div className="overflow-hidden rounded-xl border border-border">
              {filtered.map((d, i) => {
                const Icon = categoryIcon(d.category_slug);
                const st = statusMeta(d.status);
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
                    <span className="flex w-[118px] shrink-0 items-center gap-2">
                      <span className={cn('h-1.5 w-1.5 rounded-full', st.dot)} />
                      <span className="text-[12.5px] text-foreground/70">{st.label}</span>
                    </span>
                    <span className="w-[72px] shrink-0"><OwnerAvatar username={d.owner_username} /></span>
                    <span className="w-[86px] shrink-0 text-right text-[12.5px] text-muted-foreground" title={t.abs}>{t.rel}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto bg-card px-8 py-6">
          <div className="mx-auto grid max-w-[1180px] gap-3.5 [grid-template-columns:repeat(auto-fill,minmax(276px,1fr))]">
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
                    <span className={cn('pill', st.badge)}><span className="dot" />{st.label}</span>
                  </div>
                  {d.category_name && <div className="text-[12px] text-muted-foreground">{d.category_name}</div>}
                  <div className="mt-1 flex items-center gap-2 border-t border-border/60 pt-2.5">
                    <OwnerAvatar username={d.owner_username} size={22} />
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
function ReviewerFilter({
  members, me, value, onChange,
}: {
  members: Member[]; me: string | null; value: string; onChange: (v: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');

  const q = query.trim().toLowerCase();
  const suggestions = useMemo(() => {
    return members
      .filter((m) => !q || m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))
      .slice(0, 20);
  }, [members, q]);

  const label = value ? (value === me ? `Reviewer: Me` : `Reviewer: ${value}`) : 'Reviewer';

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (!o) setQuery(''); }}>
      <PopoverTrigger asChild>
        <button
          className={cn(
            'inline-flex h-8 items-center gap-1.5 rounded-md border px-3 text-[13px] font-medium transition-colors',
            value ? 'border-primary/40 text-foreground' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          <UserCheck className="h-3.5 w-3.5" />
          {label}
          <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[240px] p-0">
        <div className="border-b border-border p-2">
          <Input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search people"
            className="h-8 text-[13px]"
          />
        </div>
        <div className="max-h-[260px] overflow-y-auto py-1">
          <FilterOption label="Any reviewer" active={!value} onClick={() => { onChange(''); setOpen(false); }} />
          {me && (
            <FilterOption
              label="Me"
              sub={me}
              active={value === me}
              onClick={() => { onChange(me); setOpen(false); }}
            />
          )}
          {suggestions
            .filter((m) => m.username !== me)
            .map((m) => (
              <FilterOption
                key={m.username}
                label={m.username}
                sub={m.email || undefined}
                active={value === m.username}
                onClick={() => { onChange(m.username); setOpen(false); }}
              />
            ))}
          {suggestions.length === 0 && <div className="px-3 py-2 text-[12.5px] text-muted-foreground">No people found.</div>}
        </div>
      </PopoverContent>
    </Popover>
  );
}

function FilterOption({ label, sub, active, onClick }: { label: string; sub?: string; active?: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-[13px] transition-colors hover:bg-muted/60"
    >
      <span className="flex-1 truncate">
        <span className="font-medium">{label}</span>
        {sub && <span className="ml-1.5 text-[11.5px] text-muted-foreground">{sub}</span>}
      </span>
      {active && <Check className="h-3.5 w-3.5 text-primary" />}
    </button>
  );
}
