'use client';

/**
 * Workspace Documents (atlas #437 / #445) — master-detail: tree on the left, spec on the right in
 * ONE page. Selecting a document swaps the right pane in place, with no URL redirect.
 */

import { useParams } from 'next/navigation';
import { WorkspaceDocsExplorer } from './workspace-docs-explorer';

export default function WorkspaceDocsIndexPage() {
  const { slug } = useParams<{ slug: string }>();
  return <WorkspaceDocsExplorer slug={slug} />;
}
