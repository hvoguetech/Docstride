'use client';

// Document Types moved OUT of Settings to the top-level "Types" tab in the pivot. This old route now
// redirects to /workspaces/[slug]/types. The manager UI lives in ./manager (DocumentTypesManager),
// rendered by the new Types page outside the settings chrome.

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function DocumentTemplatesRedirect() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  useEffect(() => { if (slug) router.replace(`/workspaces/${slug}/types`); }, [slug, router]);
  return <div className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Redirecting to Types…</div>;
}
