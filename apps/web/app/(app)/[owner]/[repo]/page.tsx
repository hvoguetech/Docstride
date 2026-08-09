'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

export default function RepoPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;

  // A project's default view is Issues — the first tab in the project nav. (Docs live at the
  // workspace level now: /workspaces/{slug}/docs, reached via the workspace surface, not here.)
  useEffect(() => {
    router.replace(`/${owner}/${repo}/issues`);
  }, [owner, repo, router]);

  return null;
}
