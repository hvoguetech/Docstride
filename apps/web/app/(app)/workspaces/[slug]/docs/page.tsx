'use client';

/**
 * Workspace Documents (atlas #437 / #445) — master-detail: tree on the left, spec on the right in
 * ONE page. Selecting a document swaps the right pane in place, with no URL redirect. A "Specs" tab
 * adds the workspace-wide portfolio rollup (readiness · AC coverage · quality) that the per-repo
 * Specs tab used to provide.
 */

import { useState } from 'react';
import { useParams, useSearchParams } from 'next/navigation';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { FileText, ListChecks } from 'lucide-react';
import { WorkspaceDocsExplorer } from './workspace-docs-explorer';
import { WorkspaceSpecsOverview } from './workspace-specs-overview';

export default function WorkspaceDocsIndexPage() {
  const { slug } = useParams<{ slug: string }>();
  const sp = useSearchParams();
  const initial = sp.get('view') === 'specs' ? 'specs' : 'docs';
  const initialDoc = sp.get('doc');   // deep-link a document pre-selected (e.g. from a product)
  const [view, setView] = useState(initial);

  return (
    <Tabs value={view} onValueChange={setView} className="flex h-full flex-col">
      <TabsList className="mx-1 mt-1 w-fit">
        <TabsTrigger value="docs" className="gap-1.5">
          <FileText className="h-4 w-4" /> Documents
        </TabsTrigger>
        <TabsTrigger value="specs" className="gap-1.5">
          <ListChecks className="h-4 w-4" /> Specs
        </TabsTrigger>
      </TabsList>
      <TabsContent value="docs" className="min-h-0 flex-1">
        <WorkspaceDocsExplorer slug={slug} initialDocId={initialDoc} />
      </TabsContent>
      <TabsContent value="specs" className="min-h-0 flex-1 overflow-y-auto p-3">
        <WorkspaceSpecsOverview slug={slug} />
      </TabsContent>
    </Tabs>
  );
}
