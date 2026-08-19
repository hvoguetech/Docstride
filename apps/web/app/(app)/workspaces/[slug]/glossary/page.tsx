'use client';

/**
 * /workspaces/[slug]/glossary → redirects to the merged Governance surface's Glossary tab (atlas #629).
 * Glossary was folded into Governance (Decide · Decisions · Glossary), so this route just forwards.
 */

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function WorkspaceGlossaryRedirect() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  useEffect(() => {
    if (slug) router.replace(`/workspaces/${slug}/governance?tab=glossary`);
  }, [slug, router]);
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" /> Opening Glossary…
    </div>
  );
}
