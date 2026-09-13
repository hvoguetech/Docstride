'use client';

// The products LISTING grid was removed in the pivot — the app is "in" one product at a time via the
// rail switcher, so there's no "browse all products" page. This route now forwards to the workspace's
// remembered/first product's Overview, or to /onboarding when the workspace has no products yet.

import { useEffect, useRef } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Loader2 } from 'lucide-react';

export default function WorkspaceProductsResolver() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const done = useRef(false);

  useEffect(() => {
    if (!slug || done.current) return;
    done.current = true;
    (async () => {
      try {
        const products = await apiFetch<{ id: string }[]>(`/workspaces/${slug}/products`);
        if (Array.isArray(products) && products.length) {
          let savedP = '';
          try { savedP = window.localStorage.getItem(`settings.productId:${slug}`) || ''; } catch { /* ignore */ }
          const pick = products.find((p) => p.id === savedP) || products[0];
          router.replace(`/workspaces/${slug}/products/${pick.id}`);
        } else {
          router.replace('/onboarding');
        }
      } catch {
        router.replace('/onboarding');
      }
    })();
  }, [slug, router]);

  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
