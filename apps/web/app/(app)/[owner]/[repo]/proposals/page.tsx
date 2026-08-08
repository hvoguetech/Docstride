'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

/** Proposals folded into the unified Governance surface — redirect any old links there. */
export default function ProposalsRedirect() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();
  useEffect(() => {
    router.replace(`/${owner}/${repo}/governance`);
  }, [owner, repo, router]);
  return null;
}
