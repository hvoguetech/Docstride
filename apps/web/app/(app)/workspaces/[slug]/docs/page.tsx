'use client';

/**
 * Workspace Documents landing (atlas #437) — tree-left + empty spec pane, matching the project
 * Specs tab. Picking a document from the tree opens /workspaces/{slug}/docs/{docId}, which renders
 * the same two-pane layout with the spec on the right.
 */

import { useParams } from 'next/navigation';
import { ScrollText } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';

export default function WorkspaceDocsIndexPage() {
  const { slug } = useParams<{ slug: string }>();
  return (
    <div className="flex gap-6 px-4 py-6">
      <aside className="w-64 shrink-0 border-r pr-4">
        <WorkspaceDocsSidebar slug={slug} />
      </aside>
      <div className="flex min-w-0 flex-1 items-center justify-center py-24 text-center text-sm text-muted-foreground">
        <div>
          <ScrollText className="mx-auto h-8 w-8 opacity-40" />
          <p className="mt-3">Select a document from the tree to view it.</p>
        </div>
      </div>
    </div>
  );
}
