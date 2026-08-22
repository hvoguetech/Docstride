'use client';

// Top-level Products entry (atlas #661). Products are workspace-scoped, so this thin route resolves
// the active workspace and forwards to its products — giving a stable /products href for the main
// nav and a redirect target for the retired /projects hub. Resolution mirrors the rail:
// remembered slug → a workspace the user owns → the first.

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Loader2 } from 'lucide-react';

export default function ProductsResolverPage() {
  const router = useRouter();
  const { user } = useCurrentUser();
  const { data } = useQuery<{ workspaces: { slug: string; owner_id?: string }[] }>({
    queryKey: ['workspaces-products-resolve'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });

  useEffect(() => {
    const workspaces = data?.workspaces;
    if (!workspaces) return;
    let saved = '';
    try { saved = window.localStorage.getItem('settings.workspaceSlug') || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    router.replace(pick ? `/workspaces/${pick.slug}/products` : '/workspaces');
  }, [data, user?.id, router]);

  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
