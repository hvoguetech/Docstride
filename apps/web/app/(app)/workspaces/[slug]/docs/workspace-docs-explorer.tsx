'use client';

/**
 * Workspace Documents master-detail (atlas #445) — tree left, spec right, in ONE page. Selecting a
 * document in the tree swaps the right pane in place (state, no URL redirect). `initialDocId` lets a
 * deep link (/workspaces/{slug}/docs/{docId}) open with that doc pre-selected.
 */

import { useState } from 'react';
import { ScrollText } from 'lucide-react';
import { WorkspaceDocsSidebar } from './workspace-docs-sidebar';
import { WorkspaceDocReader } from './workspace-doc-reader';

export function WorkspaceDocsExplorer({ slug, initialDocId = null }: {
  slug: string; initialDocId?: string | null;
}) {
  const [selectedId, setSelectedId] = useState<string | null>(initialDocId);
  return (
    <div className="flex h-[calc(100vh-8rem)] gap-6 px-4 py-6">
      <aside className="w-64 shrink-0 overflow-y-auto border-r pr-4">
        <WorkspaceDocsSidebar slug={slug} activeDocId={selectedId} onSelectDoc={setSelectedId} />
      </aside>
      <div className="min-w-0 flex-1 overflow-y-auto">
        {selectedId ? (
          <WorkspaceDocReader slug={slug} docId={selectedId} />
        ) : (
          <div className="flex h-full items-center justify-center text-center text-sm text-muted-foreground">
            <div>
              <ScrollText className="mx-auto h-8 w-8 opacity-40" />
              <p className="mt-3">Select a document from the tree to view it.</p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
