'use client';

// Products — the first-class spine of the PM operating model (atlas: Product-centric workflow).
// This page is now just the list + a single entry point: "New product" opens the wizard, which
// itself offers Quick create vs Guided setup and folds in the workspace business profile (#660).

import { useParams } from 'next/navigation';
import Link from 'next/link';
import { useApi } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Boxes, ArrowLeft, Loader2, Plus, FolderOpen, FileText } from 'lucide-react';

interface Product {
  id: string; name: string; slug: string; description?: string | null;
  project_count: number; spec_count: number;
}

export default function ProductsPage() {
  const params = useParams();
  const slug = params.slug as string;
  const { data: products, loading, error } = useApi<Product[]>(`/workspaces/${slug}/products`);

  const list = products ?? [];

  return (
    <div className="container mx-auto max-w-5xl space-y-6 px-4 py-8">
      <div>
        <Button variant="ghost" size="sm" className="-ml-2 mb-2" asChild>
          <Link href={`/workspaces/${slug}`}><ArrowLeft className="mr-1 h-4 w-4" /> Back to workspace</Link>
        </Button>
        <div className="flex items-center gap-3">
          <Boxes className="h-7 w-7 text-primary" />
          <div>
            <h1 className="text-2xl font-bold">Products</h1>
            <p className="text-sm text-muted-foreground">
              Each internal application, with its own understanding. Specs and projects hang off a product.
            </p>
          </div>
          <Button asChild className="ml-auto gap-1.5">
            <Link href={`/workspaces/${slug}/products/new`}><Plus className="h-4 w-4" /> New product</Link>
          </Button>
        </div>
      </div>

      <Card>
        <CardHeader>
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-2 text-base"><Boxes className="h-4 w-4" /> All products</CardTitle>
            <Badge variant="secondary">{list.length}</Badge>
          </div>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="flex justify-center py-10"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
          ) : error ? (
            <p className="py-4 text-sm text-destructive">Couldn&apos;t load products.</p>
          ) : list.length === 0 ? (
            <div className="flex flex-col items-center gap-3 py-10 text-center">
              <p className="text-sm text-muted-foreground">No products yet.</p>
              <Button asChild className="gap-1.5">
                <Link href={`/workspaces/${slug}/products/new`}><Plus className="h-4 w-4" /> Create your first product</Link>
              </Button>
            </div>
          ) : (
            <div className="divide-y divide-border">
              {list.map((p) => (
                <Link key={p.id} href={`/workspaces/${slug}/products/${p.id}`}
                  className="flex items-center gap-3 py-3 transition-colors hover:bg-muted/60">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted"><Boxes className="h-4 w-4" /></div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-medium">{p.name}</div>
                    {p.description && <p className="truncate text-xs text-muted-foreground">{p.description}</p>}
                  </div>
                  <div className="flex shrink-0 items-center gap-3 text-xs text-muted-foreground">
                    <span className="inline-flex items-center gap-1"><FolderOpen className="h-3.5 w-3.5" /> {p.project_count}</span>
                    <span className="inline-flex items-center gap-1"><FileText className="h-3.5 w-3.5" /> {p.spec_count}</span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
