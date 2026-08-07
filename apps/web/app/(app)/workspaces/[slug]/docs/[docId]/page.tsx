'use client';

/**
 * Deep link to a workspace document (atlas #445) — opens the Documents master-detail with this doc
 * pre-selected. Further tree selections update the right pane in place (no URL change). The doc
 * reader + "attach to a project" flow live in WorkspaceDocReader.
 */

import { useParams } from 'next/navigation';
import { WorkspaceDocsExplorer } from '../workspace-docs-explorer';

export default function WorkspaceDocPage() {
  const { slug, docId } = useParams<{ slug: string; docId: string }>();
  return <WorkspaceDocsExplorer slug={slug} initialDocId={docId} />;
}
