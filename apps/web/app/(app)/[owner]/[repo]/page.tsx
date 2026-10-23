'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { ROUTES } from '@/lib/routes';

export default function RepoPage() {
  const params = useParams();
  const router = useRouter();
  const owner = params.owner as string;
  const repo = params.repo as string;

  // Opening a project lands on its Specs page in the Documents section.
  useEffect(() => {
    router.replace(ROUTES.documentsProject(owner, repo));
  }, [owner, repo, router]);

  return null;
}
