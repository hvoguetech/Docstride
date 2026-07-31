'use client';

/**
 * Hides the workspace nav bar on the immersive Documents view (atlas #445): the two-pane
 * tree/spec surface owns the full height, so the workspace sub-nav (Overview / Team / …) is
 * suppressed under /workspaces/{slug}/docs. Every other workspace page keeps it.
 */

import { usePathname } from 'next/navigation';
import { WorkspaceNav } from '@/components/navigation/main-nav';

export function WorkspaceNavGate({ slug }: { slug: string }) {
  const pathname = usePathname() || '';
  if (pathname.startsWith(`/workspaces/${slug}/docs`)) return null;
  return (
    <div className="container mx-auto px-4">
      <WorkspaceNav slug={slug} />
    </div>
  );
}
