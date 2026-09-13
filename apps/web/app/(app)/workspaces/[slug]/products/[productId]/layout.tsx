'use client';

// Product layout — the shell for a single product's tab routes (Overview · Specs · Knowledge ·
// Activity · Settings), whose navigation is rendered by the left rail. It fetches the product + its
// specs ONCE, derives the shared metrics, and exposes the product-scoped actions — create a spec,
// open a spec in the document editor — to every tab via ProductContext.
//
// There's no in-content product toolbar: the rail's product switcher already names the active
// product, and a spec is a document, so it opens in the canonical document editor
// (/workspaces/{slug}/docs/{id}) rather than a bespoke product chat.

import { useMemo, useState } from 'react';
import { useParams, usePathname, useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { apiFetch, useApi } from '@/lib/use-api';
import { Loader2 } from 'lucide-react';
import { useDialogs } from '@/components/ui/prompt-dialog';
import {
  type Product, type ListingResponse, computeMetrics,
} from '../product-shared';
import { ProductProvider } from './product-context';

export default function ProductLayout({ children }: { children: React.ReactNode }) {
  const params = useParams();
  const router = useRouter();
  const pathname = usePathname();
  const slug = params.slug as string;
  const productId = params.productId as string;
  // The Specs tab renders the full Documents explorer, which owns its own full-height two-pane layout
  // and scrolling — so it breaks out of the padded, max-width, single-scroll container the other tabs use.
  const isSpecs = (pathname ?? '').endsWith('/specs');
  const { prompt, node: dialogNode } = useDialogs();

  const { data: product, loading, error, refetch } = useApi<Product>(`/workspaces/${slug}/products/${productId}`);
  // Enriched workspace listing → filter to THIS product's specs (status · owner · comments · reviewers).
  const { data: listing, loading: listingLoading } = useApi<ListingResponse>(`/workspaces/${slug}/documents/listing`);
  const { data: docTypes } = useApi<{ slug: string; name: string }[]>(`/workspaces/${slug}/document-categories`);
  const [creating, setCreating] = useState(false);

  const specs = useMemo(() => {
    const rows = (listing?.documents ?? []).filter((d) => d.product_id === productId);
    return [...rows].sort((a, b) => new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime());
  }, [listing, productId]);
  const metrics = useMemo(() => computeMetrics(specs), [specs]);

  // ── product-scoped actions ────────────────────────────────────────────────
  // Open an existing spec in the canonical document editor.
  const openSpec = (docId: string) => router.push(`/workspaces/${slug}/docs/${docId}`);

  // Create a new spec ON this product (documents.product_id = productId, homed in the product's
  // Documents folder server-side), then open it in the editor.
  async function newSpec() {
    if (creating || !product) return;
    const title = (await prompt({
      title: 'New spec', label: 'Spec title', defaultValue: 'Untitled spec',
      placeholder: 'Untitled spec', confirmText: 'Create',
    }))?.trim();
    if (!title) return;
    setCreating(true);
    try {
      const d = await apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
        method: 'POST', body: JSON.stringify({ title, product_id: productId }),
      });
      refetch();
      if (d?.id) router.push(`/workspaces/${slug}/docs/${d.id}`);
      else setCreating(false);
    } catch (e: any) { toast.error(e?.message || 'Could not create the spec'); setCreating(false); }
  }

  if (loading) return <div className="flex justify-center py-20"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  if (error || !product) return <div className="mx-auto max-w-4xl px-4 py-8 text-sm text-destructive">Couldn&apos;t load this product.</div>;

  return (
    <ProductProvider value={{
      slug, productId, product, specs, metrics, docTypes: docTypes ?? [],
      busy: listingLoading && !listing, creating, refetch, newSpec, openSpec,
    }}>
      <div className="flex h-full flex-col bg-background">
        {isSpecs ? (
          // Specs = the Documents explorer: full-bleed, it manages its own two-pane layout + scroll.
          <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
        ) : (
          <div className="min-h-0 flex-1 overflow-y-auto">
            <div className="px-8 py-6"><div className="mx-auto max-w-[1180px]">{children}</div></div>
          </div>
        )}
      </div>
      {dialogNode}
    </ProductProvider>
  );
}
