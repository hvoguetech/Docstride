'use client';

// The Access page was merged into Team (one place for members, roles, invitations, teams & agents).
// Kept as a redirect so old links/bookmarks to /access still land somewhere sensible.

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

export default function AccessRedirect() {
  const params = useParams();
  const slug = params.slug as string;
  const router = useRouter();
  useEffect(() => { router.replace(`/workspaces/${slug}/team`); }, [slug, router]);
  return null;
}
