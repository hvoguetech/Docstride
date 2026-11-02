'use client';

// The redesigned page is the issue page now; keep old /v2 links working.
import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

export default function IssueV2Redirect() {
  const { owner, repo, number } = useParams<{ owner: string; repo: string; number: string }>();
  const router = useRouter();
  useEffect(() => { router.replace(`/${owner}/${repo}/issues/${number}`); }, [owner, repo, number, router]);
  return null;
}
