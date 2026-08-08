'use client';

/**
 * The repo-scoped doc reader was consolidated into the workspace Documents surface (which now has
 * full parity — Spec Agent rail, decomposition coverage, linked issues, questions). This route
 * redirects a repo doc deep-link to /workspaces/{slug}/docs/{docId}, resolving the repo's workspace.
 * Falls back to the repo Issues page only for the (currently non-existent) no-workspace repo.
 */

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';
import { useRepoDocsRedirect } from '@/lib/use-repo-docs-redirect';

export default function RepoDocRedirect() {
  const { owner, repo, docId } = useParams<{ owner: string; repo: string; docId: string }>();
  const router = useRouter();
  const { pending } = useRepoDocsRedirect(owner, repo, docId);
  useEffect(() => {
    if (!pending) router.replace(`/${owner}/${repo}/issues`);
  }, [pending, owner, repo, router]);

  return (
    <div className="flex items-center justify-center py-16 text-muted-foreground">
      <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Opening in Documents…
    </div>
  );
}
