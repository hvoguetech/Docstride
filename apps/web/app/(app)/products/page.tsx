'use client';

// Legacy /products entry. The products LISTING page was removed in the pivot (the app is "in" one
// product at a time via the rail switcher), so this thin route resolves the active workspace and
// forwards to its remembered/first product's Overview — or to /onboarding when the workspace has no
// products yet. Kept as a stable target for the retired /projects hub and any lingering links.

import { useEffect, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Loader2 } from 'lucide-react';

export default function ProductsResolverPage() {
  const router = useRouter();
  const { user } = useCurrentUser();
  const done = useRef(false);
  const { data } = useQuery<{ workspaces: { slug: string; owner_id?: string }[] }>({
    queryKey: ['workspaces-products-resolve'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });

  useEffect(() => {
    const workspaces = data?.workspaces;
    if (!workspaces || done.current) return;
    done.current = true;
    (async () => {
      let saved = '';
      try { saved = window.localStorage.getItem('settings.workspaceSlug') || ''; } catch { /* ignore */ }
      const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
      const ws = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
      if (!ws) { router.replace('/workspaces'); return; }
      try {
        const products = await apiFetch<{ id: string }[]>(`/workspaces/${ws.slug}/products`);
        if (Array.isArray(products) && products.length) {
          let savedP = '';
          try { savedP = window.localStorage.getItem(`settings.productId:${ws.slug}`) || ''; } catch { /* ignore */ }
          const pick = products.find((p) => p.id === savedP) || products[0];
          router.replace(`/workspaces/${ws.slug}/products/${pick.id}`);
        } else {
          router.replace('/onboarding');
        }
      } catch {
        router.replace('/onboarding');
      }
    })();
  }, [data, user?.id, router]);

  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
