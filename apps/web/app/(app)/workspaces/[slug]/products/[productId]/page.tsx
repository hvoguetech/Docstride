'use client';

// Product · Overview — the product dashboard (health · metric strip · specs in flight · recent
// activity · what the agent knows). Reads the shared product data from ProductContext (fetched once
// in the product layout); the other tabs (Specs · Knowledge · Activity · Settings) are sibling routes
// driven by the left rail. All numbers are derived from REAL data — the product's specs, bound repos
// and confirmed Model.

import { useMemo } from 'react';
import { useRouter } from 'next/navigation';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  Loader2, Sparkles, CheckCircle2, Plus, AlertTriangle, ArrowRight, Inbox, Activity as ActivityIcon,
} from 'lucide-react';
import {
  deriveCollaborators,
  RepoChip, PresenceStack, StatTile, Panel, SpecListRow, ActivityList,
} from '../product-shared';
import { useProductCtx } from './product-context';

export default function ProductOverviewPage() {
  const router = useRouter();
  const { slug, productId, product, specs, metrics, busy, creating, newSpec } = useProductCtx();

  const repos = product.projects ?? [];
  const people = useMemo(() => deriveCollaborators(specs), [specs]);
  const inFlight = specs.filter((s) => s.status !== 'approved').slice(0, 5);
  const hasModel = !!(product.model_confirmed_at || product.model);

  const goSpecs = () => router.push(`/workspaces/${slug}/products/${productId}/specs`);
  const goKnowledge = () => router.push(`/workspaces/${slug}/products/${productId}/knowledge`);

  return (
    <div className="flex flex-col gap-5">
      {/* Description + bound repos + people. The product name, status and actions live in the
          header toolbar (and the rail switcher), so the Overview body doesn't repeat them. */}
      {(product.description || repos.length > 0 || people.length > 0) && (
        <div className="flex flex-col gap-3">
          {product.description && <div className="max-w-[680px] text-[13.5px] text-muted-foreground">{product.description}</div>}
          {(repos.length > 0 || people.length > 0) && (
            <div className="flex flex-wrap items-center gap-2">
              {repos.map((r) => <RepoChip key={r.id} repo={r} />)}
              {people.length > 0 && <PresenceStack people={people} />}
            </div>
          )}
        </div>
      )}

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
          action={metrics.total ? <button onClick={goSpecs} className="text-[12.5px] font-semibold text-primary hover:underline">View all</button> : undefined}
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
                  ? 'Draft the first spec for this product — it opens in the document editor.'
                  : 'Onboard a product doc to draft the Product Model, then start speccing features.'}
              </div>
              <div className="mt-3 flex justify-center gap-2">
                <Button size="sm" onClick={newSpec} disabled={creating} className="gap-1.5">
                  {creating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} New spec
                </Button>
                {!hasModel && <Button size="sm" variant="outline" onClick={goKnowledge} className="gap-1.5"><Sparkles className="h-3.5 w-3.5" /> Onboard a doc</Button>}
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
              <Button variant="outline" size="sm" onClick={goKnowledge} className="mt-3.5 w-full gap-1.5">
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
