'use client';

// Product detail — the product-centric operating view (Ramanaos Redesign). Everything about a product
// now lives HERE in its own tabbed view instead of being scattered across the Documents explorer and
// workspace Settings: a dashboard Overview (health · metrics · specs in flight · recent activity · what
// the agent knows), the product's Specs, its Knowledge (the confirmed Product Model + onboarding), its
// Documents folder, an Activity log, and product-scoped Settings.
//
// All numbers are derived from REAL data — the enriched documents listing filtered to this product, the
// product's bound repos and its confirmed Model. Signals the API doesn't expose (e.g. a rework-rate
// trend) are omitted rather than faked.

import { useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { relativeTime } from '@/lib/relative-time';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Textarea } from '@/components/ui/textarea';
import {
  Boxes, Loader2, Sparkles, CheckCircle2, Plus, ChevronRight,
  AlertTriangle, ArrowRight, Inbox, Activity as ActivityIcon,
} from 'lucide-react';
import { ModelView } from '../product-model-view';
import { ModelDraftEditor } from '../product-model-draft-editor';
import {
  type Product, type SpecRow, type ListingResponse, type Metrics,
  twoLetters, computeMetrics, deriveCollaborators, productHealth,
  Avatar, PresenceStack, RepoChip, StatTile, Panel, SpecListRow, ProductDocsCard,
} from '../product-shared';

type TabKey = 'overview' | 'specs' | 'knowledge' | 'documents' | 'activity' | 'settings';

export default function ProductDetailPage() {
  const params = useParams();
  const router = useRouter();
  const slug = params.slug as string;
  const productId = params.productId as string;

  const { data: product, loading, error, refetch } = useApi<Product>(`/workspaces/${slug}/products/${productId}`);
  // Enriched workspace listing → filter to THIS product's specs (status · owner · comments · reviewers).
  const { data: listing, loading: listingLoading } = useApi<ListingResponse>(`/workspaces/${slug}/documents/listing`);
  const { data: docTypes } = useApi<{ slug: string; name: string }[]>(`/workspaces/${slug}/document-categories`);

  const [tab, setTab] = useState<TabKey>('overview');
  const [starting, setStarting] = useState(false);

  const specs = useMemo(() => {
    const rows = (listing?.documents ?? []).filter((d) => d.product_id === productId);
    return [...rows].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
  }, [listing, productId]);
  const metrics = useMemo(() => computeMetrics(specs), [specs]);
  const people = useMemo(() => deriveCollaborators(specs), [specs]);

  // ── product-scoped actions (unchanged intent from the original page) ──────────
  async function startProductChat(title: string, extra?: { document_id?: string }) {
    if (starting || !product) return;
    setStarting(true);
    try {
      const s = await apiFetch<{ id: string }>(`/workspaces/${slug}/chat-sessions`, {
        method: 'POST', body: JSON.stringify({ product_id: productId, title, ...(extra || {}) }),
      });
      router.push(`/builder?ws=${slug}&chat=${s.id}`);
    } catch (e: any) { toast.error(e?.message || 'Could not start a chat'); setStarting(false); }
  }
  const discussInBuilder = () => startProductChat(`Chat · ${product!.name}`);
  const addFeature = () => startProductChat(`New feature · ${product!.name}`);
  const modifyFeature = (docId: string, docTitle: string) =>
    startProductChat(`Modify · ${docTitle || 'feature'}`, { document_id: docId });

  if (loading) return <div className="flex justify-center py-20"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  if (error || !product) return <div className="mx-auto max-w-4xl px-4 py-8 text-sm text-destructive">Couldn&apos;t load this product.</div>;

  const health = productHealth(product, metrics);
  const repos = product.projects ?? [];
  const specsBusy = listingLoading && !listing;

  const TABS: { key: TabKey; label: string; count?: number }[] = [
    { key: 'overview', label: 'Overview' },
    { key: 'specs', label: 'Specs', count: metrics.total || undefined },
    { key: 'knowledge', label: 'Knowledge', count: product.model?.glossary?.length || undefined },
    { key: 'documents', label: 'Documents', count: product.spec_count || undefined },
    { key: 'activity', label: 'Activity' },
    { key: 'settings', label: 'Settings' },
  ];

  return (
    <div className="flex h-full flex-col bg-background">
      {/* Breadcrumb header */}
      <div className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-6">
        <Link href={`/workspaces/${slug}/products`} className="text-[13px] text-muted-foreground hover:text-foreground">Products</Link>
        <ChevronRight className="h-3.5 w-3.5 text-border" />
        <span className="text-[13.5px] font-semibold">{product.name}</span>
        <div className="ml-auto flex items-center gap-2">
          <Button onClick={discussInBuilder} disabled={starting} size="sm" variant="outline" className="gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-primary" /> Ask about this product
          </Button>
          <Button onClick={addFeature} disabled={starting} size="sm" className="gap-1.5">
            {starting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} New
          </Button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {/* Hero */}
        <div className="border-b border-border bg-card px-8 pt-6">
          <div className="mx-auto max-w-[1180px]">
            <div className="flex items-start gap-3.5">
              <span className="flex h-[46px] w-[46px] shrink-0 items-center justify-center rounded-[13px] bg-primary text-[16px] font-bold text-primary-foreground">{twoLetters(product.name)}</span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2.5">
                  <span className="text-[22px] font-semibold tracking-tight">{product.name}</span>
                  <span className={cn('health', health.cls)}><span className="dot" />{health.label}</span>
                </div>
                {product.description && <div className="mt-1 max-w-[640px] text-[13.5px] text-muted-foreground">{product.description}</div>}
                {(repos.length > 0 || people.length > 0) && (
                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {repos.map((r) => <RepoChip key={r.id} repo={r} />)}
                    {people.length > 0 && <PresenceStack people={people} />}
                  </div>
                )}
              </div>
            </div>

            {/* Tabs */}
            <div className="mt-5 flex gap-6">
              {TABS.map((t) => (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key)}
                  className={cn(
                    'flex items-center gap-2 border-b-2 pb-2.5 text-[13.5px] transition-colors',
                    tab === t.key ? 'border-primary font-semibold text-primary' : 'border-transparent font-medium text-muted-foreground hover:text-foreground',
                  )}
                >
                  {t.label}
                  {t.count != null && (
                    <span className="rounded-full bg-muted px-1.5 py-px text-[11px] font-medium text-muted-foreground">{t.count}</span>
                  )}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Tab body */}
        <div className="px-8 py-6">
          <div className="mx-auto max-w-[1180px]">
            {tab === 'overview' && (
              <OverviewTab
                slug={slug} product={product} specs={specs} metrics={metrics}
                busy={specsBusy} onSeeAll={() => setTab('specs')} onSeeKnowledge={() => setTab('knowledge')}
                onOnboard={() => setTab('knowledge')} onNewFeature={addFeature} onAsk={discussInBuilder}
              />
            )}
            {tab === 'specs' && (
              <SpecsTab slug={slug} specs={specs} busy={specsBusy} onNewFeature={addFeature} onModify={modifyFeature} />
            )}
            {tab === 'knowledge' && (
              <KnowledgeTab slug={slug} productId={productId} product={product} refetch={refetch} />
            )}
            {tab === 'documents' && (
              product.folder_id
                ? <ProductDocsCard slug={slug} folderId={product.folder_id} productId={productId} onModify={modifyFeature} />
                : <EmptyNote>This product has no Documents folder yet.</EmptyNote>
            )}
            {tab === 'activity' && <ActivityTab specs={specs} busy={specsBusy} />}
            {tab === 'settings' && (
              <SettingsTab slug={slug} productId={productId} product={product} docTypes={docTypes ?? []} refetch={refetch} />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function EmptyNote({ children }: { children: React.ReactNode }) {
  return <div className="rounded-2xl border border-dashed border-border bg-card/50 px-5 py-10 text-center text-[13px] text-muted-foreground">{children}</div>;
}

// ── Overview ─────────────────────────────────────────────────────────────────
function OverviewTab({
  slug, product, specs, metrics, busy, onSeeAll, onSeeKnowledge, onOnboard, onNewFeature, onAsk,
}: {
  slug: string; product: Product; specs: SpecRow[]; metrics: Metrics; busy: boolean;
  onSeeAll: () => void; onSeeKnowledge: () => void; onOnboard: () => void; onNewFeature: () => void; onAsk: () => void;
}) {
  const inFlight = specs.filter((s) => s.status !== 'approved').slice(0, 5);
  const hasModel = !!(product.model_confirmed_at || product.model);

  return (
    <div className="flex flex-col gap-5">
      {/* Metric strip — all derived from this product's specs */}
      <div className="flex flex-wrap items-center gap-x-10 gap-y-4 px-1 pb-1">
        <StatTile label="Specs in flight" value={metrics.inFlight}
          delta={metrics.updatedThisWeek ? `${metrics.updatedThisWeek} updated this week` : undefined} tone="ok" />
        <StatTile label="Approved" value={metrics.approved}
          delta={metrics.total ? `of ${metrics.total} specs` : undefined} tone="muted" />
        <StatTile label="Open comments" value={metrics.openComments}
          delta={metrics.commentedSpecs ? `on ${metrics.commentedSpecs} spec${metrics.commentedSpecs === 1 ? '' : 's'}` : undefined}
          tone={metrics.openComments ? 'warn' : 'muted'} />
        <StatTile label="Awaiting review" value={metrics.inReview}
          delta={metrics.stale ? `${metrics.stale} stale` : undefined} tone={metrics.inReview ? 'warn' : 'muted'} />
      </div>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[1.65fr_1fr]">
        {/* Specs in flight */}
        <Panel
          title="Specs in flight"
          meta={metrics.total ? `${metrics.inFlight} active · ${metrics.approved} done` : undefined}
          action={metrics.total ? <button onClick={onSeeAll} className="text-[12.5px] font-semibold text-primary hover:underline">View all</button> : undefined}
        >
          {busy ? (
            <div className="flex justify-center py-10"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
          ) : inFlight.length ? (
            <div>
              {inFlight.map((s, i) => <SpecListRow key={s.id} slug={slug} spec={s} first={i === 0} />)}
            </div>
          ) : metrics.approved > 0 ? (
            <div className="px-4 py-8 text-center text-[13px] text-muted-foreground">
              Nothing in flight — all {metrics.approved} spec{metrics.approved === 1 ? '' : 's'} approved. Nicely done.
            </div>
          ) : (
            <div className="px-5 py-9 text-center">
              <Inbox className="mx-auto h-6 w-6 text-muted-foreground/60" />
              <div className="mt-2 text-[13.5px] font-medium">No specs yet</div>
              <div className="mx-auto mt-1 max-w-[340px] text-[12.5px] text-muted-foreground">
                {hasModel
                  ? 'Draft the first feature spec for this product in the Builder.'
                  : 'Onboard a product doc to draft the Product Model, then start speccing features.'}
              </div>
              <div className="mt-3 flex justify-center gap-2">
                <Button size="sm" onClick={onNewFeature} className="gap-1.5"><Plus className="h-3.5 w-3.5" /> New feature</Button>
                {!hasModel && <Button size="sm" variant="outline" onClick={onOnboard} className="gap-1.5"><Sparkles className="h-3.5 w-3.5" /> Onboard a doc</Button>}
              </div>
            </div>
          )}
        </Panel>

        {/* Right column: recent activity + what the agent knows */}
        <div className="flex flex-col gap-4">
          <Panel title="Recent activity">
            <div className="px-4 py-4">
              {busy ? (
                <div className="flex justify-center py-4"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
              ) : <ActivityList specs={specs} limit={4} />}
            </div>
          </Panel>

          <Panel>
            <div className="px-4 py-4">
              <div className="mb-2.5 flex items-center gap-2">
                <Sparkles className="h-3.5 w-3.5 text-primary" />
                <span className="text-[14px] font-semibold">What the agent knows</span>
              </div>
              <p className="mb-3 text-[12.5px] leading-[19px] text-muted-foreground">
                Indexed {product.project_count ?? 0} repo{(product.project_count ?? 0) === 1 ? '' : 's'}, {product.spec_count ?? 0} document{(product.spec_count ?? 0) === 1 ? '' : 's'}
                {product.model?.decisions?.length ? ` and ${product.model.decisions.length} decision record${product.model.decisions.length === 1 ? '' : 's'}` : ''} for this product.
              </p>
              <div className="flex flex-col gap-1.5">
                <KnowLine ok={!!product.model_confirmed_at}
                  label={product.model_confirmed_at ? 'Product model confirmed' : product.model_draft ? 'Model drafted — awaiting confirm' : 'No product model yet'} />
                {product.model?.glossary?.length ? (
                  <KnowLine ok label={`Glossary — ${product.model.glossary.length} term${product.model.glossary.length === 1 ? '' : 's'}`} />
                ) : null}
                {metrics.stale > 0 && (
                  <KnowLine warn label={`${metrics.stale} doc${metrics.stale === 1 ? '' : 's'} stale > 90 days`} />
                )}
              </div>
              <Button variant="outline" size="sm" onClick={onSeeKnowledge} className="mt-3.5 w-full gap-1.5">
                Review knowledge <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </Panel>
        </div>
      </div>
    </div>
  );
}

function KnowLine({ ok, warn, label }: { ok?: boolean; warn?: boolean; label: string }) {
  const Icon = warn ? AlertTriangle : ok ? CheckCircle2 : ActivityIcon;
  return (
    <div className={cn('flex items-center gap-2 text-[12.5px]', warn ? 'text-warning' : 'text-foreground/80')}>
      <Icon className={cn('h-3.5 w-3.5 shrink-0', warn ? 'text-warning' : ok ? 'text-success' : 'text-muted-foreground')} />
      {label}
    </div>
  );
}

// Recent activity, derived from the product's specs (review requests · approvals · edits).
function ActivityList({ specs, limit }: { specs: SpecRow[]; limit?: number }) {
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

// ── Specs ────────────────────────────────────────────────────────────────────
const SPEC_FILTERS: { key: string; label: string }[] = [
  { key: 'all', label: 'All' },
  { key: 'draft', label: 'Draft' },
  { key: 'in_review', label: 'In review' },
  { key: 'approved', label: 'Approved' },
  { key: 'indexed', label: 'Indexed' },
];

function SpecsTab({ slug, specs, busy, onNewFeature, onModify }: {
  slug: string; specs: SpecRow[]; busy: boolean; onNewFeature: () => void; onModify: (id: string, title: string) => void;
}) {
  const [filter, setFilter] = useState('all');
  const rows = filter === 'all' ? specs : specs.filter((s) => s.status === filter);
  const counts = useMemo(() => {
    const c: Record<string, number> = { all: specs.length };
    for (const s of specs) c[s.status] = (c[s.status] ?? 0) + 1;
    return c;
  }, [specs]);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <div className="segmented">
          {SPEC_FILTERS.map((f) => (
            <button key={f.key} data-active={filter === f.key} onClick={() => setFilter(f.key)}>
              {f.label}{counts[f.key] ? <span className="ml-1 opacity-60">{counts[f.key]}</span> : ''}
            </button>
          ))}
        </div>
        <Button size="sm" onClick={onNewFeature} className="ml-auto gap-1.5"><Plus className="h-3.5 w-3.5" /> New feature</Button>
      </div>

      <Panel>
        {busy ? (
          <div className="flex justify-center py-12"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : rows.length ? (
          <div>
            {rows.map((s, i) => (
              <div key={s.id} className={cn('group flex items-center', i > 0 && 'border-t border-border/70')}>
                <div className="min-w-0 flex-1"><SpecListRow slug={slug} spec={s} first /></div>
                <button
                  type="button" onClick={() => onModify(s.id, s.title)}
                  title="Modify this feature in the Builder (enhance)"
                  className="mr-3 hidden shrink-0 items-center gap-1 rounded px-2 py-1 text-[11.5px] font-medium text-primary hover:bg-primary/10 group-hover:inline-flex"
                >
                  Modify
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="px-5 py-12 text-center text-[13px] text-muted-foreground">
            {specs.length ? 'No specs match this filter.' : 'No specs on this product yet. Start one with “New feature”.'}
          </div>
        )}
      </Panel>
    </div>
  );
}

// ── Knowledge (the confirmed Product Model + onboarding) ──────────────────────
function KnowledgeTab({ slug, productId, product, refetch }: {
  slug: string; productId: string; product: Product; refetch: () => void;
}) {
  const [text, setText] = useState('');
  const [onboarding, setOnboarding] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const draft = product.model_draft;
  const confirmed = product.model;

  async function onboard() {
    if (!text.trim() || onboarding) return;
    setOnboarding(true); setActionError(null);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}/onboard`, {
        method: 'POST', body: JSON.stringify({ text: text.trim() }),
      });
      setText('');
      await refetch();
    } catch (e: any) { setActionError(e?.message || 'Could not draft a model from that doc'); }
    finally { setOnboarding(false); }
  }

  return (
    <div className="space-y-5">
      {actionError && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{actionError}</div>}

      {!confirmed && !draft && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base"><Sparkles className="h-4 w-4" /> Onboard from a doc</CardTitle>
            <CardDescription>Paste a PRD / README / wiki export. We&apos;ll draft the Product Model and reflect it back for you to confirm.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <Textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} placeholder="Paste the product document here…" />
            <div className="flex justify-end">
              <Button onClick={onboard} disabled={onboarding || !text.trim()} className="gap-1.5">
                {onboarding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Understand this
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {draft && (
        <Card className="border-primary/40">
          <CardHeader>
            <div className="flex items-center justify-between">
              <CardTitle className="flex items-center gap-2 text-base"><Sparkles className="h-4 w-4 text-primary" /> Here&apos;s what I understand</CardTitle>
              <Badge variant="outline" className="text-[10px]">draft — not yet confirmed</Badge>
            </div>
            <CardDescription>Edit anything that&apos;s off, answer the open questions to re-draft a better model, then confirm it as the source of truth.</CardDescription>
          </CardHeader>
          <CardContent>
            <ModelDraftEditor slug={slug} productId={productId} draft={draft} onChanged={refetch} />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base"><Boxes className="h-4 w-4" /> Product Model</CardTitle>
            {confirmed && product.model_confirmed_at && (
              <Badge variant="secondary" className="gap-1"><CheckCircle2 className="h-3 w-3" /> confirmed</Badge>
            )}
          </div>
          <CardDescription>The validated understanding of this product — the spine everything grounds against.</CardDescription>
        </CardHeader>
        <CardContent>
          {confirmed ? <ModelView m={confirmed} /> : (
            <p className="py-4 text-sm text-muted-foreground">No confirmed model yet. Onboard a doc above, review the draft, and confirm it.</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ── Activity ─────────────────────────────────────────────────────────────────
function ActivityTab({ specs, busy }: { specs: SpecRow[]; busy: boolean }) {
  return (
    <Panel title="Activity" meta="Derived from this product's specs">
      <div className="px-4 py-4">
        {busy ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : <ActivityList specs={specs} />}
      </div>
    </Panel>
  );
}

// ── Settings (product-scoped — pulled in from the workspace Settings sprawl) ───
function SettingsTab({ slug, productId, product, docTypes, refetch }: {
  slug: string; productId: string; product: Product; docTypes: { slug: string; name: string }[]; refetch: () => void;
}) {
  const [savingType, setSavingType] = useState(false);

  async function setFeatureType(cat: string) {
    setSavingType(true);
    try {
      await apiFetch(`/workspaces/${slug}/products/${productId}`, {
        method: 'PATCH', body: JSON.stringify({ default_spec_category: cat }),
      });
      await refetch();
    } catch (e: any) { toast.error(e?.message || 'Could not save the default feature-spec type'); }
    finally { setSavingType(false); }
  }

  return (
    <div className="max-w-[720px] space-y-4">
      <Panel title="Feature specs">
        <div className="flex flex-wrap items-center gap-3 px-4 py-4">
          <div className="min-w-0 flex-1">
            <div className="text-[13.5px] font-medium">Default spec type</div>
            <div className="text-[12.5px] text-muted-foreground">New features (“Add a feature”) open pre-structured with this document type.</div>
          </div>
          <div className="flex items-center gap-2">
            <select
              value={product.default_spec_category || ''}
              disabled={savingType}
              onChange={(e) => setFeatureType(e.target.value)}
              className="h-8 rounded-md border bg-background px-2 text-sm"
            >
              <option value="">Default (unstructured)</option>
              {docTypes.map((t) => <option key={t.slug} value={t.slug}>{t.name}</option>)}
            </select>
            {savingType && <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />}
          </div>
        </div>
      </Panel>

      <Panel title="Bound repositories" meta={`${product.project_count ?? 0} repo${(product.project_count ?? 0) === 1 ? '' : 's'}`}>
        <div className="px-4 py-4">
          {product.projects?.length ? (
            <div className="flex flex-wrap gap-2">{product.projects.map((r) => <RepoChip key={r.id} repo={r} />)}</div>
          ) : (
            <p className="text-[12.5px] text-muted-foreground">No repositories bound to this product yet.</p>
          )}
        </div>
      </Panel>

      <Panel title="Danger zone">
        <div className="flex items-center justify-between px-4 py-4">
          <div className="text-[12.5px] text-muted-foreground">Rename, edit the description or delete this product in workspace settings.</div>
          <Button variant="outline" size="sm" asChild><Link href={`/workspaces/${slug}/settings`}>Open workspace settings</Link></Button>
        </div>
      </Panel>
    </div>
  );
}
