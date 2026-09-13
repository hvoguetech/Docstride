'use client';

// Product · Specs — a product's specs are just its documents (atlas #654 scoping), so this tab IS the
// workspace Documents explorer, confined to this product: the same master-detail surface (folder tree
// on the left, a read-only preview of the selected doc on the right), the same table / cards / folders
// views, the same folder structuring — every new spec or folder homed on the product. Replaces the old
// flat "features" list. Modify/open a spec routes to the canonical document editor.

import { useSearchParams } from 'next/navigation';
import { useProductCtx } from '../product-context';
import { WorkspaceDocsExplorer } from '@/app/(app)/workspaces/[slug]/docs/workspace-docs-explorer';

export default function ProductSpecsPage() {
  const { slug, productId, product } = useProductCtx();
  // `?doc=<id>` deep-links a spec pre-selected in the preview pane — used by onboarding to open the
  // product's starter spec, and by any link that wants to land on a specific spec.
  const initialDoc = useSearchParams().get('doc');
  return (
    <WorkspaceDocsExplorer
      slug={slug}
      initialDocId={initialDoc}
      product={{ productId, rootFolderId: product.folder_id ?? null, productName: product.name }}
    />
  );
}
