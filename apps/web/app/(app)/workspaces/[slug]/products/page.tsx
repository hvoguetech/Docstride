'use client';

// Products — the first-class spine of the PM operating model. Reskinned to the redesign's
// product-grid (the design's "isProducts"): rich cards with a health heuristic, spec/project
// counts and a readiness rail, plus a "New product" tile. Data is the workspace product list;
// fields the API doesn't yet expose (collaborator avatars, approved/blocked breakdown) are
// omitted rather than faked.

import { useParams } from 'next/navigation';
import Link from 'next/link';
import { useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Plus, ArrowUpDown, ChevronDown, Loader2 } from 'lucide-react';

interface Product {
  id: string; name: string; slug: string; description?: string | null;
  project_count: number; spec_count: number;
}

function twoLetters(name: string) {
  const p = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((p[0]?.[0] ?? '') + (p[1]?.[0] ?? '')).toUpperCase() || name.slice(0, 2).toUpperCase();
}

export default function ProductsPage() {
  const params = useParams();
  const slug = params.slug as string;
  const { data, loading, error } = useApi<Product[]>(`/workspaces/${slug}/products`);
  const list = data ?? [];

  return (
    <div className="flex h-full flex-col bg-background">
      {/* Header */}
      <div className="flex shrink-0 items-end gap-4 px-8 pt-7">
        <div>
          <div className="text-[20px] font-semibold tracking-tight text-foreground">Products</div>
          <div className="mt-1 text-[13px] text-muted-foreground">
            {loading ? 'Loading…' : `${list.length} ${list.length === 1 ? 'product' : 'products'} in this workspace`}
          </div>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <button className="inline-flex h-8 items-center gap-1.5 rounded-[9px] border border-border bg-card px-2.5 text-[12.5px] font-medium text-foreground/80 hover:bg-muted">
            <ArrowUpDown className="h-3 w-3 text-muted-foreground" /> Last activity
            <ChevronDown className="h-3 w-3 text-muted-foreground" />
          </button>
          <Link
            href={`/workspaces/${slug}/products/new`}
            className="inline-flex h-8 items-center gap-1.5 rounded-[9px] bg-primary px-3 text-[13px] font-semibold text-primary-foreground"
          >
            <Plus className="h-3.5 w-3.5" /> New product
          </Link>
        </div>
      </div>

      {/* Grid */}
      <div className="min-h-0 flex-1 overflow-y-auto px-8 pb-12 pt-6">
        <div className="mx-auto max-w-[1180px]">
          {loading ? (
            <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
          ) : error ? (
            <p className="py-8 text-sm text-destructive">Couldn&apos;t load products.</p>
          ) : (
            <div className="grid gap-3.5 [grid-template-columns:repeat(auto-fill,minmax(276px,1fr))]">
              {list.map((p) => <ProductCard key={p.id} slug={slug} p={p} />)}
              <Link
                href={`/workspaces/${slug}/products/new`}
                className="flex min-h-[200px] flex-col items-center justify-center gap-2 rounded-[14px] border border-dashed border-border p-4 text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
              >
                <span className="flex h-[34px] w-[34px] items-center justify-center rounded-[10px] border border-border bg-card"><Plus className="h-[17px] w-[17px]" /></span>
                <span className="text-[13.5px] font-semibold text-foreground/80">New product</span>
                <span className="max-w-[200px] text-center text-[12px] leading-[17px]">Quick create, or let it read a repo and draft the model.</span>
              </Link>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function ProductCard({ slug, p }: { slug: string; p: Product }) {
  const isNew = p.spec_count === 0;
  return (
    <Link
      href={`/workspaces/${slug}/products/${p.id}`}
      className="flex flex-col gap-3 rounded-[14px] border border-border bg-card p-4 shadow-panel transition-shadow hover:shadow-md"
    >
      <div className="flex items-center gap-2.5">
        <span className="flex h-[34px] w-[34px] shrink-0 items-center justify-center rounded-[10px] bg-primary text-[12px] font-bold text-primary-foreground">
          {twoLetters(p.name)}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[15px] font-semibold tracking-tight">{p.name}</span>
          <span className="block truncate text-[11.5px] text-muted-foreground">{p.slug}</span>
        </span>
        <span className={cn('health', isNew ? 'health-new' : 'health-ok')}>
          <span className="dot" /> {isNew ? 'New' : 'Active'}
        </span>
      </div>
      <div className="line-clamp-2 min-h-[38px] text-[13px] leading-[19px] text-muted-foreground">
        {p.description || 'No description yet.'}
      </div>
      <div className="mt-1 flex items-center gap-3 border-t border-border/70 pt-3 text-[12px] text-muted-foreground">
        <span>{p.spec_count} {p.spec_count === 1 ? 'spec' : 'specs'} · {p.project_count} {p.project_count === 1 ? 'project' : 'projects'}</span>
      </div>
    </Link>
  );
}
