'use client';

/**
 * Dashboard — the workspace home (and the post-login landing). Reachable from the rail's Workspace
 * section (above Documents). It resolves the active workspace itself (remembered → owned → first),
 * like /documents does, so its href can stay workspace-agnostic.
 *
 * Content is workspace-scoped: the workspace's Products (open one → its Overview) and its most
 * recent Documents. Product creation is intentionally NOT offered here — a new product is always
 * created through the product switcher in the rail (→ /onboarding), so there's one canonical flow.
 * The "How it works" explainer only shows while the workspace is still being set up (no products
 * or no documents yet); once both exist it steps aside for the real overview.
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { relativeTime } from '@/lib/relative-time';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { FileText, Boxes, ArrowRight, Sparkles, Package } from 'lucide-react';
import { HowItWorksFlow } from './how-it-works-flow';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

interface Ws { slug: string; name?: string; owner_id?: string }
interface Product { id: string; name: string; slug?: string; description?: string | null; updated_at?: string }
interface DocRow { id: string; title: string; updated_at: string; status: string; product_name?: string | null }
interface ListingResponse { documents: DocRow[]; total: number }

const STATUS_PILL: Record<string, { label: string; badge: string }> = {
  draft:     { label: 'Draft',     badge: 'pill-muted' },
  in_review: { label: 'In review', badge: 'pill-warn' },
  approved:  { label: 'Approved',  badge: 'pill-ok' },
  indexed:   { label: 'Indexed',   badge: 'pill-info' },
};
const statusPill = (s: string) => STATUS_PILL[s] ?? STATUS_PILL.draft;

function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || name[0].toUpperCase();
}

export default function DashboardPage() {
  const { user } = useCurrentUser();
  const [slug, setSlug] = useState<string | null>(null);

  // Resolve the active workspace the same way the shell/documents do: remembered → owned → first.
  const { data: wsData } = useQuery<{ workspaces: Ws[] }>({
    queryKey: ['dash-workspaces'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });
  const workspaces = useMemo(() => wsData?.workspaces ?? [], [wsData]);

  useEffect(() => {
    if (!workspaces.length || slug) return;
    let saved = '';
    try { saved = localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setSlug(pick.slug);
  }, [workspaces, user?.id, slug]);

  const { data: products, isLoading: pLoading } = useQuery<Product[]>({
    queryKey: ['dash-products', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/products`),
    enabled: !!slug,
    retry: false,
  });
  // scope=workspace → only workspace-level documents (product_id IS NULL). A product's own docs are
  // private to that product (they surface on the product's Specs/Knowledge tabs), not on the
  // workspace dashboard, unless/until they're shared up to the workspace.
  const { data: listing, isLoading: dLoading } = useQuery<ListingResponse>({
    queryKey: ['dash-docs', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/documents/listing?scope=workspace`),
    enabled: !!slug,
    retry: false,
  });

  const wsName = workspaces.find((w) => w.slug === slug)?.name || slug || 'Workspace';
  const productList = products ?? [];
  const docs = useMemo(() => (listing?.documents ?? []).slice(0, 6), [listing]);
  const loading = !slug || pLoading || dLoading;

  // Signed in but no workspace at all — the shell routes here to /onboarding, but guard anyway.
  if (wsData && workspaces.length === 0) {
    return (
      <div className="container mx-auto px-4 py-16 text-center">
        <span className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
        <h3 className="text-lg font-semibold">Set up your workspace</h3>
        <p className="mx-auto mt-1 max-w-sm text-muted-foreground">Create a workspace to start writing specs, standards and research.</p>
        <Button className="mt-4" asChild><Link href="/onboarding">Get started <ArrowRight className="h-4 w-4" /></Link></Button>
      </div>
    );
  }

  // The explainer only helps while the workspace is still empty-ish (per the design: show when
  // there are no documents, or no products at all). Once both exist, the overview stands alone.
  const showHowItWorks = !loading && (productList.length === 0 || docs.length === 0);

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          {loading ? <Skeleton className="h-7 w-40" /> : <h1 className="t-display truncate">{wsName}</h1>}
          <p className="mt-0.5 text-muted-foreground">Your workspace at a glance — products and recent documents.</p>
        </div>
        <Button variant="outline" className="shrink-0 gap-1.5" asChild>
          <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
        </Button>
      </div>

      <div className={showHowItWorks ? 'grid gap-8 lg:grid-cols-[300px_1fr]' : ''}>
        {showHowItWorks && (
          <aside className="lg:sticky lg:top-6 lg:self-start">
            <HowItWorksFlow />
          </aside>
        )}

        <div className="min-w-0 space-y-10">
          {/* ── Products ─────────────────────────────────────────────── */}
          <section>
            <div className="mb-3 flex items-center gap-2">
              <Boxes className="h-4 w-4 text-muted-foreground" />
              <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Products</h2>
            </div>
            {loading ? (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-24" />)}
              </div>
            ) : productList.length === 0 ? (
              <Card className="flex flex-col items-start gap-1 p-5">
                <p className="text-sm font-medium">No products yet</p>
                <p className="text-sm text-muted-foreground">
                  Add one from the product switcher at the top of the sidebar — it walks you through setup.
                </p>
              </Card>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {productList.map((p) => (
                  <Link
                    key={p.id}
                    href={`/workspaces/${slug}/products/${p.id}`}
                    className="group flex flex-col gap-2 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-muted/30"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-[11px] font-bold text-primary">
                        {initials(p.name)}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{p.name}</span>
                      <ArrowRight className="h-4 w-4 -translate-x-1 text-muted-foreground opacity-0 transition-all group-hover:translate-x-0 group-hover:opacity-100" />
                    </div>
                    {p.description && <p className="line-clamp-2 text-xs text-muted-foreground">{p.description}</p>}
                    {p.updated_at && <p className="mt-auto text-[11px] text-muted-foreground" title={relativeTime(p.updated_at).abs}>Updated {relativeTime(p.updated_at).rel}</p>}
                  </Link>
                ))}
              </div>
            )}
          </section>

          {/* ── Recent documents ─────────────────────────────────────── */}
          <section>
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-muted-foreground" />
                <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Recent documents</h2>
              </div>
              {!loading && docs.length > 0 && (
                <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'} className="text-xs font-medium text-primary hover:underline">
                  View all
                </Link>
              )}
            </div>
            {loading ? (
              <div className="space-y-2">
                {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-12" />)}
              </div>
            ) : docs.length === 0 ? (
              <Card className="flex flex-col items-start gap-1 p-5">
                <p className="text-sm font-medium">No documents yet</p>
                <p className="text-sm text-muted-foreground">
                  Write specs, standards and research in Documents — each with its own AI assistant.
                </p>
                <Button size="sm" className="mt-3 gap-1.5" asChild>
                  <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
                </Button>
              </Card>
            ) : (
              <Card className="divide-y divide-border overflow-hidden p-0">
                {docs.map((d) => {
                  const sp = statusPill(d.status);
                  return (
                    <Link
                      key={d.id}
                      href={`/workspaces/${slug}/docs/${d.id}`}
                      className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted/40"
                    >
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">{d.title || 'Untitled'}</span>
                      {d.product_name && (
                        <span className="hidden items-center gap-1 text-xs text-muted-foreground sm:inline-flex">
                          <Package className="h-3 w-3" /> {d.product_name}
                        </span>
                      )}
                      <span className={`pill ${sp.badge} shrink-0`}>{sp.label}</span>
                      <span className="hidden w-20 shrink-0 text-right text-[11px] text-muted-foreground md:block" title={relativeTime(d.updated_at).abs}>{relativeTime(d.updated_at).rel}</span>
                    </Link>
                  );
                })}
              </Card>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
