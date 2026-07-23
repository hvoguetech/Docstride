'use client';

/** Builder — attach-existing-repo mode (atlas #309, epic #302). Scan this project's GitHub repo,
 * review the detected run recipe, build a live preview, and promote changes to a PR. */

import { useParams } from 'next/navigation';
import { AttachRepo } from '@/components/builder/attach-repo';

export default function BuilderPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();

  return (
    <div className="container mx-auto px-4 py-6 space-y-4">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Builder</h1>
        <p className="text-muted-foreground">
          Attach {owner}/{repo}’s existing GitHub repo — scan it, preview it live, and enhance it.
        </p>
      </div>
      <AttachRepo owner={owner} repo={repo} />
    </div>
  );
}
