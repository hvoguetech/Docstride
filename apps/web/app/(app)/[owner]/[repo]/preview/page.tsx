'use client';

/** Interactive preview page (atlas #259) — build a live preview of this project and iterate. */

import { useParams, useSearchParams } from 'next/navigation';
import { PreviewPane } from '@/components/preview/preview-pane';

export default function PreviewPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const documentId = useSearchParams().get('doc') || undefined;

  return (
    <div className="container mx-auto px-4 py-6 space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Live preview</h1>
        <p className="text-muted-foreground">
          Build {owner}/{repo} interactively — watch it run, iterate, then promote to a PR.
        </p>
      </div>
      <PreviewPane owner={owner} repo={repo} documentId={documentId} />
    </div>
  );
}
