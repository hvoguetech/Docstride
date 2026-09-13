'use client';

// Legacy product-create route. Product creation now has a single canonical flow — the onboarding
// wizard (/onboarding?product=1) reached from the rail's product switcher — so this old per-workspace
// wizard just forwards there, remembering the workspace on the way so onboarding lands in the right
// one. Kept as a stable redirect for any lingering links (e.g. bookmarks) to /products/new.

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function NewProductRedirect() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();

  useEffect(() => {
    try { if (slug) localStorage.setItem('settings.workspaceSlug', slug); } catch { /* ignore */ }
    router.replace('/onboarding?product=1');
  }, [slug, router]);

  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
