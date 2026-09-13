'use client';

// Product · Settings — per-product membership management (the pivot's product-level ACL). Everything
// else that used to live here has its own home: the default spec type + bound repos surface on their
// own tabs, and rename/description/delete live in workspace settings. So this page is Members only.

import { useProductCtx } from '../product-context';
import { MembersPanel } from './members-panel';

export default function ProductSettingsPage() {
  const { slug, productId, product } = useProductCtx();
  const canManageMembers = product.my_role === 'admin' || product.my_role === 'product_admin';

  return (
    <div className="max-w-[720px] space-y-4">
      <MembersPanel slug={slug} productId={productId} canManage={canManageMembers} />
    </div>
  );
}
