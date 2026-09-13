// Scope for the shared Documents explorer (workspace-docs-explorer + sidebar + listing). Omitted →
// the workspace Documents view. Provided → a single Product's Specs tab: the same master-detail
// surface confined to the product's own folder subtree, with every new doc/folder homed on the
// product (atlas #654 doc scoping). Kept in its own module so the explorer, sidebar and listing can
// all import the type without a circular dependency.

export interface ProductDocsScope {
  productId: string;
  rootFolderId: string | null;   // the product's Documents folder (product.folder_id)
  productName: string;
}
