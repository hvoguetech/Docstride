import type { ReactNode } from 'react';
import { DocumentTabsShell } from './document-tabs';

// Documents tabs: the strip of open documents stays mounted while you move between the listing and
// documents (see document-tabs.tsx).
export default function WorkspaceDocsLayout({ children }: { children: ReactNode }) {
  return <DocumentTabsShell>{children}</DocumentTabsShell>;
}
