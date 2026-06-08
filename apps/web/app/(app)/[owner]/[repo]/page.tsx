'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

export default function RepoPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;

  // Redirect to Issues tab — no overview page
  useEffect(() => {
    router.replace(`/${owner}/${repo}/issues`);
  }, [owner, repo, router]);

  return null;
}