'use client';

// Shared building blocks for the product view (Ramanaos Redesign — product-centric consolidation).
// Types, small presentational pieces and the derived-data helpers used across the Overview, Specs,
// Knowledge, Activity and Settings tabs. Everything here reads REAL product data (the enriched
// documents listing filtered to this product, the product's bound repos and its confirmed Model) —
// nothing is faked; a signal the API doesn't expose is simply omitted.

import Link from 'next/link';
import { useState } from 'react';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { relativeTime } from '@/lib/relative-time';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { RichKgDialog } from '@/components/governance/rich-kg-view';
import {
  FileText, BookOpen, Compass, FolderOpen, Folder, Loader2, Plus, Network, MessageSquare,
  ChevronRight, Paperclip,
} from 'lucide-react';
import type { PModel } from './product-model-view';

// ── Types ───────────────────────────────────────────────────────────────────
export interface RepoRef { id: string; name: string; owner?: string | null }

export interface Product {
  id: string; name: string; slug: string; description?: string | null;
  folder_id?: string | null;
  default_spec_category?: string | null;
  project_count?: number; spec_count?: number;
  projects?: RepoRef[] | null;           // bound repos (detail) → the "owns these repos" chips
  model?: PModel | null; model_draft?: PModel | null; model_confirmed_at?: string | null;
  // The requesting user's effective role on this product: 'admin' (workspace owner/admin),
  // 'product_admin', 'member', or null. Gates product membership management in Settings.
  my_role?: string | null;
}

export interface Reviewer { username: string; status: string }
export interface SpecRow {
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
export interface ListingResponse { documents: SpecRow[]; total: number; waiting_on_me: number }

// ── Small helpers ─────────────────────────────────────────────────────────────
export function twoLetters(name: string) {
  const p = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((p[0]?.[0] ?? '') + (p[1]?.[0] ?? '')).toUpperCase() || name.slice(0, 2).toUpperCase();
}
export function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.replace(/[^a-zA-Z0-9]+/g, ' ').trim().split(' ').filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}
// Deterministic avatar tint from a name — matches the Documents listing so a person keeps one colour.
const AVATAR_COLORS = ['#4F46E5', '#0F766E', '#7C3AED', '#B45309', '#BE123C', '#2563EB', '#047857'];
export function avatarColor(name: string) {
  let h = 0;
  for (let i = 0; i < name.length; i++) h = (h * 31 + name.charCodeAt(i)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}
export function categoryIcon(slug?: string | null) {
  const s = (slug || '').toLowerCase();
  if (s.includes('research')) return BookOpen;
  if (s.includes('decision')) return Compass;
  return FileText;
}

export const STATUS_META: Record<string, { label: string; badge: string; dot: string }> = {
  draft:     { label: 'Draft',     badge: 'pill-muted', dot: 'bg-muted-foreground' },
  in_review: { label: 'In review', badge: 'pill-warn',  dot: 'bg-warning' },
  approved:  { label: 'Approved',  badge: 'pill-ok',    dot: 'bg-success' },
  indexed:   { label: 'Indexed',   badge: 'pill-info',  dot: 'bg-info' },
};
export const statusMeta = (s: string) => STATUS_META[s] ?? STATUS_META.draft;

export const STALE_DAYS = 90;
export const isStale = (iso?: string | null) => {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  return !isNaN(t) && (Date.now() - t) / 86_400_000 > STALE_DAYS;
};
const isThisWeek = (iso?: string | null) => {
  if (!iso) return false;
  const t = new Date(iso).getTime();
  return !isNaN(t) && (Date.now() - t) / 86_400_000 <= 7;
};

// The product's people, derived from who owns / reviews its specs (real, product-scoped — there is no
// product-membership table, so we don't invent one). Owners first (they carry avatar colours), then
// any reviewers, deduped.
export interface Person { name: string; avatar?: string | null }
export function deriveCollaborators(specs: SpecRow[]): Person[] {
  const seen = new Map<string, Person>();
  for (const s of specs) {
    if (s.owner_username && !seen.has(s.owner_username)) {
      seen.set(s.owner_username, { name: s.owner_username, avatar: s.owner_avatar_url });
    }
  }
  for (const s of specs) {
    for (const r of s.reviewers || []) {
      if (r.username && !seen.has(r.username)) seen.set(r.username, { name: r.username });
    }
  }
  return [...seen.values()];
}

export interface Metrics {
  total: number; inFlight: number; approved: number; inReview: number;
  openComments: number; commentedSpecs: number; updatedThisWeek: number; stale: number;
}
export function computeMetrics(specs: SpecRow[]): Metrics {
  let inFlight = 0, approved = 0, inReview = 0, openComments = 0, commentedSpecs = 0, updatedThisWeek = 0, stale = 0;
  for (const s of specs) {
    if (s.status === 'approved') approved++; else inFlight++;
    if (s.status === 'in_review') inReview++;
    if (s.comment_count > 0) { openComments += s.comment_count; commentedSpecs++; }
    if (isThisWeek(s.updated_at)) updatedThisWeek++;
    if (isStale(s.updated_at) && s.status !== 'approved') stale++;
  }
  return { total: specs.length, inFlight, approved, inReview, openComments, commentedSpecs, updatedThisWeek, stale };
}

export function productHealth(product: Product, m: Metrics): { label: string; cls: string } {
  if (!product.model_confirmed_at && !product.model) return { label: 'Draft model', cls: 'health-new' };
  if (m.stale > 0 || m.inReview > 0) return { label: 'Needs review', cls: 'health-warn' };
  return { label: 'Healthy', cls: 'health-ok' };
}

// ── Presentational atoms ──────────────────────────────────────────────────────
export function Avatar({ name, avatar, size = 24, ring = false }: {
  name?: string | null; avatar?: string | null; size?: number; ring?: boolean;
}) {
  if (avatar) {
    return (
      <img src={avatar} alt={name || ''} title={name || undefined}
        style={{ width: size, height: size }}
        className={cn('shrink-0 rounded-full object-cover', ring && 'ring-2 ring-card')} />
    );
  }
  return (
    <span
      title={name || undefined}
      style={{ width: size, height: size, background: name ? avatarColor(name) : 'hsl(var(--muted))', fontSize: size * 0.4 }}
      className={cn('inline-flex shrink-0 items-center justify-center rounded-full font-semibold text-white', ring && 'ring-2 ring-card')}
    >
      {initials(name)}
    </span>
  );
}

// Overlapping avatar stack (hero presence).
export function PresenceStack({ people, max = 4 }: { people: Person[]; max?: number }) {
  const shown = people.slice(0, max);
  const extra = people.length - shown.length;
  return (
    <span className="presence ml-1">
      {shown.map((p) => (
        <Avatar key={p.name} name={p.name} avatar={p.avatar} size={24} ring />
      ))}
      {extra > 0 && (
        <span className="presence-more inline-flex h-6 w-6 items-center justify-center rounded-full bg-muted text-[9.5px] font-semibold text-muted-foreground ring-2 ring-card">
          +{extra}
        </span>
      )}
    </span>
  );
}

export function RepoChip({ repo }: { repo: RepoRef }) {
  const full = repo.owner ? `${repo.owner}/${repo.name}` : repo.name;
  return (
    <span className="inline-flex h-[26px] items-center gap-1.5 rounded-lg border border-border bg-muted/60 px-2.5 font-mono text-[11px] text-muted-foreground">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3 shrink-0"><path d="M15 6a9 9 0 0 0-9 9V3" /><circle cx="18" cy="6" r="3" /><circle cx="6" cy="18" r="3" /></svg>
      {full}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const st = statusMeta(status);
  return <span className={cn('pill', st.badge)}><span className="dot" />{st.label}</span>;
}

// A soft floating panel with an optional header (title + count + action).
export function Panel({ title, meta, action, children, className }: {
  title?: React.ReactNode; meta?: React.ReactNode; action?: React.ReactNode;
  children: React.ReactNode; className?: string;
}) {
  return (
    <section className={cn('overflow-hidden rounded-2xl border border-border bg-card shadow-panel', className)}>
      {(title || action) && (
        <header className="flex items-center gap-2.5 border-b border-border px-4 py-3">
          {title && <span className="text-[14px] font-semibold">{title}</span>}
          {meta && <span className="text-[11.5px] text-muted-foreground">{meta}</span>}
          {action && <span className="ml-auto">{action}</span>}
        </header>
      )}
      {children}
    </section>
  );
}

// One metric tile in the Overview strip.
export function StatTile({ label, value, delta, tone = 'muted' }: {
  label: string; value: React.ReactNode; delta?: string;
  tone?: 'ok' | 'warn' | 'muted';
}) {
  return (
    <div className="min-w-[120px]">
      <div className="t-micro">{label}</div>
      <div className="mt-1.5 flex items-baseline gap-2">
        <span className="text-[24px] font-semibold tracking-tight">{value}</span>
        {delta && (
          <span className={cn('text-[12px] font-semibold',
            tone === 'ok' ? 'text-success' : tone === 'warn' ? 'text-warning' : 'text-muted-foreground')}>
            {delta}
          </span>
        )}
      </div>
    </div>
  );
}

// A single spec row (used by the Overview "in flight" list and the Specs tab).
export function SpecListRow({ slug, spec, first }: { slug: string; spec: SpecRow; first?: boolean }) {
  const Icon = categoryIcon(spec.category_slug);
  const t = relativeTime(spec.updated_at);
  const sub = [spec.category_name, spec.comment_count ? `${spec.comment_count} comment${spec.comment_count === 1 ? '' : 's'}` : null]
    .filter(Boolean).join(' · ');
  return (
    <Link
      href={`/workspaces/${slug}/docs/${spec.id}`}
      className={cn('flex items-center gap-3 px-4 py-3 transition-colors hover:bg-primary/[0.04]', !first && 'border-t border-border/70')}
    >
      <Icon className="h-[15px] w-[15px] shrink-0 text-muted-foreground" />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[13.5px] font-medium">{spec.title || 'Untitled'}</span>
        {sub && <span className="block truncate text-[11.5px] text-muted-foreground">{sub}</span>}
      </span>
      <StatusBadge status={spec.status} />
      <Avatar name={spec.owner_username} avatar={spec.owner_avatar_url} size={24} />
      <span className="w-[62px] shrink-0 text-right text-[11.5px] text-muted-foreground" title={t.abs}>{t.rel}</span>
    </Link>
  );
}

// Recent activity, derived from the product's specs (review requests · approvals · edits).
// Shared by the Overview and Activity tabs.
export function ActivityList({ specs, limit }: { specs: SpecRow[]; limit?: number }) {
  const items = specs.slice(0, limit ?? specs.length);
  if (!items.length) return <div className="py-3 text-center text-[12.5px] text-muted-foreground">No activity yet.</div>;
  return (
    <div className="flex flex-col gap-3.5">
      {items.map((s) => {
        const t = relativeTime(s.updated_at);
        const who = s.owner_username || 'Someone';
        let verb: React.ReactNode = <>updated</>;
        if (s.status === 'approved') verb = <>approved</>;
        else if (s.status === 'in_review') verb = <>requested review on</>;
        else if (s.status === 'indexed') verb = <>indexed</>;
        return (
          <div key={s.id} className="flex gap-2.5">
            <Avatar name={s.owner_username} avatar={s.owner_avatar_url} size={24} />
            <div className="min-w-0 flex-1 text-[12.5px] leading-[18px] text-foreground/80">
              <span className="font-semibold">{who}</span> {verb} <span className="font-medium">{s.title || 'a spec'}</span>
              {s.comment_count > 0 && <span className="text-muted-foreground"> · {s.comment_count} comment{s.comment_count === 1 ? '' : 's'}</span>}
              <span className="mt-0.5 block text-[11.5px] text-muted-foreground" title={t.abs}>{t.rel}</span>
            </div>
          </div>
        );
      })}
    </div>
  );
}

// ── ProductDocsCard — the product's Documents folder + scaffolded knowledge base (atlas #662/#663).
// A navigable browser: drill into subfolders (breadcrumbs to climb back out), open a document, or
// jump to the full Documents explorer. The knowledge base is a deep tree, so a flat first-level list
// hid everything below it — hence the drill-down.
interface FolderRef { id: string; name: string }
interface FolderContents {
  folder?: FolderRef;
  folders: FolderRef[];
  documents: { id: string; title: string }[];
  files?: { id: string; name?: string | null; filename?: string | null }[];
}
export function ProductDocsCard({ slug, folderId, productId, onModify }: {
  slug: string; folderId: string; productId: string; onModify?: (docId: string, title: string) => void;
}) {
  // Breadcrumb trail — starts at the product's root Documents folder.
  const [trail, setTrail] = useState<FolderRef[]>([{ id: folderId, name: 'Documents' }]);
  const current = trail[trail.length - 1];
  const { data, loading, refetch } = useApi<FolderContents>(
    `/workspaces/${slug}/folders/${current.id}/contents`, [current.id]);
  const folders = data?.folders ?? [];
  const docs = data?.documents ?? [];
  const files = data?.files ?? [];

  const [candidates, setCandidates] = useState<{ id: string; title: string; product_id?: string | null }[] | null>(null);
  const [sel, setSel] = useState('');
  const [attaching, setAttaching] = useState(false);
  const [graphOpen, setGraphOpen] = useState(false);

  const openFolder = (f: FolderRef) => setTrail((t) => [...t, { id: f.id, name: f.name }]);
  const jumpTo = (idx: number) => setTrail((t) => t.slice(0, idx + 1));

  async function openPicker() {
    setSel(''); setCandidates(null);
    try {
      const r = await apiFetch<{ documents: { id: string; title: string; product_id?: string | null }[] }>(
        `/workspaces/${slug}/documents`);
      setCandidates((r.documents ?? []).filter((d) => (d.product_id ?? null) !== productId));
    } catch { setCandidates([]); }
  }
  async function attach() {
    if (!sel || attaching) return;
    setAttaching(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/documents`, {
        method: 'POST', body: JSON.stringify({ document_id: sel }),
      });
      toast.success('Spec attached to this product');
      setCandidates(null); setSel(''); refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not attach the spec'); }
    finally { setAttaching(false); }
  }

  return (
    <Panel
      title={<span className="inline-flex items-center gap-2"><FolderOpen className="h-4 w-4" /> Documents</span>}
      action={
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={openPicker} className="gap-1"><Plus className="h-3.5 w-3.5" /> Attach spec</Button>
          <Button variant="outline" size="sm" onClick={() => setGraphOpen(true)} className="gap-1"><Network className="h-3.5 w-3.5" /> Knowledge graph</Button>
          <Button variant="outline" size="sm" asChild><Link href={`/workspaces/${slug}/docs`}>Open in Documents</Link></Button>
        </div>
      }
    >
      {/* Breadcrumb trail — root is always clickable; the last crumb is the current folder. */}
      <div className="flex flex-wrap items-center gap-1 px-4 pb-1.5 pt-3 text-[12.5px]">
        {trail.map((c, i) => (
          <span key={c.id} className="flex items-center gap-1">
            {i > 0 && <ChevronRight className="h-3 w-3 shrink-0 text-muted-foreground/60" />}
            {i < trail.length - 1 ? (
              <button onClick={() => jumpTo(i)} className="text-muted-foreground hover:text-foreground">{c.name}</button>
            ) : (
              <span className="font-medium text-foreground">{c.name}</span>
            )}
          </span>
        ))}
      </div>
      <div className="px-4 pb-1 text-[12px] text-muted-foreground">
        {trail.length === 1
          ? 'This product’s folder — where onboarding uploads land and its knowledge base lives.'
          : `${folders.length + docs.length + files.length} item${folders.length + docs.length + files.length === 1 ? '' : 's'} in this folder.`}
      </div>

      {candidates !== null && (
        <div className="mx-4 mb-2 mt-2 flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 p-2">
          <select value={sel} onChange={(e) => setSel(e.target.value)}
            className="h-8 min-w-0 flex-1 rounded-md border bg-background px-2 text-sm">
            <option value="">{candidates.length ? 'Select a spec to attach…' : 'No other specs in this workspace'}</option>
            {candidates.map((d) => (
              <option key={d.id} value={d.id}>{d.title || 'Untitled'}{d.product_id ? ' (on another product)' : ''}</option>
            ))}
          </select>
          <Button size="sm" onClick={attach} disabled={!sel || attaching} className="gap-1">
            {attaching ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Attach
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setCandidates(null)} disabled={attaching}>Cancel</Button>
        </div>
      )}

      <div className="px-4 pb-4 pt-1">
        {loading ? (
          <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : (folders.length || docs.length || files.length) ? (
          <div className="divide-y divide-border">
            {folders.map((f) => (
              <button key={f.id} onClick={() => openFolder(f)}
                className="flex w-full items-center gap-2 py-2 text-left text-sm transition-colors hover:text-primary">
                <Folder className="h-4 w-4 shrink-0 text-muted-foreground" />
                <span className="min-w-0 flex-1 truncate">{f.name}</span>
                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-muted-foreground/60" />
              </button>
            ))}
            {docs.map((d) => (
              <div key={d.id} className="group flex items-center gap-2 py-2 text-sm">
                <Link href={`/workspaces/${slug}/docs/${d.id}`} className="flex min-w-0 flex-1 items-center gap-2 transition-colors hover:text-primary">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" /> <span className="truncate">{d.title || 'Untitled'}</span>
                </Link>
                {onModify && (
                  <button type="button" onClick={() => onModify(d.id, d.title)}
                    title="Modify this feature in the Builder (enhance)"
                    className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-primary opacity-0 transition hover:bg-primary/10 focus:opacity-100 group-hover:opacity-100">
                    <MessageSquare className="h-3 w-3" /> Modify
                  </button>
                )}
              </div>
            ))}
            {files.map((f) => (
              <div key={f.id} className="flex items-center gap-2 py-2 text-sm text-muted-foreground">
                <Paperclip className="h-4 w-4 shrink-0" /> <span className="truncate">{f.name || f.filename || 'File'}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="py-4 text-sm text-muted-foreground">This folder is empty.</p>
        )}
      </div>
      <RichKgDialog wsSlug={slug} folderId={current.id} folderName={current.name} open={graphOpen} onOpenChange={setGraphOpen} />
    </Panel>
  );
}
