'use client';

// Product · Activity — the product's activity log, derived from its specs (review requests · approvals
// · edits). Reads the shared specs from ProductContext.

import { Loader2 } from 'lucide-react';
import { Panel, ActivityList } from '../../product-shared';
import { useProductCtx } from '../product-context';

export default function ProductActivityPage() {
  const { specs, busy } = useProductCtx();
  return (
    <Panel title="Activity" meta="Derived from this product's specs">
      <div className="px-4 py-4">
        {busy ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : <ActivityList specs={specs} />}
      </div>
    </Panel>
  );
}
