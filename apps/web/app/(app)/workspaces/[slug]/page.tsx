'use client';

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';

// The workspace default landing redirects to the Team tab. The old cross-repo "overview"
// dashboard (stats / releases / boards) added no value over the per-project surfaces, so the
// workspace root now opens straight on Team (the workspace nav's first real tab).
export default function WorkspacePage() {
  const params = useParams();
  const router = useRouter();
  const slug = params.slug as string;

  useEffect(() => {
    router.replace(`/workspaces/${slug}/team`);
  }, [slug, router]);

  return null;
}
