'use client';

/**
 * Workspace Documents (atlas #437 / #445) — master-detail: tree on the left, the selected document on
 * the right, in ONE page. Selecting a document swaps the right pane in place, with no URL redirect.
 *
 * The "Specs" tab was removed (product call): the workspace-wide portfolio rollup lives in
 * `workspace-specs-overview.tsx`, still reachable if we choose to surface it again, but Documents is
 * now the whole page — no tab strip stealing a row of vertical space above the explorer.
 */

import { useParams, useSearchParams } from 'next/navigation';
import { WorkspaceDocsExplorer } from './workspace-docs-explorer';

export default function WorkspaceDocsIndexPage() {
  const { slug } = useParams<{ slug: string }>();
  const sp = useSearchParams();
  const initialDoc = sp.get('doc');   // deep-link a document pre-selected (e.g. from a product)

  return <WorkspaceDocsExplorer slug={slug} initialDocId={initialDoc} />;
}
