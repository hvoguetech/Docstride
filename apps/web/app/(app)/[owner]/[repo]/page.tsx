'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useRepoDocsRedirect } from '@/lib/use-repo-docs-redirect';

export default function RepoPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;

  // Docs live at the workspace level now — clicking a project lands on the workspace Documents page.
  // useRepoDocsRedirect sends us to /workspaces/{slug}/docs; if the repo has no workspace it returns
  // pending=false and we fall back to the (legacy) repo docs page.
  const { pending } = useRepoDocsRedirect(owner, repo);
  useEffect(() => {
    if (!pending) router.replace(`/${owner}/${repo}/docs`);
  }, [pending, owner, repo, router]);

  return null;
}
