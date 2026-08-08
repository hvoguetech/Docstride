'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

/** Directions folded into the unified Governance surface — redirect any old links there. */
export default function DirectionsRedirect() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();
  useEffect(() => {
    router.replace(`/${owner}/${repo}/governance?tab=directions`);
  }, [owner, repo, router]);
  return null;
}
