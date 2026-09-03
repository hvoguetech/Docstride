import { ReactNode } from 'react';

interface WorkspaceLayoutProps {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}

// Workspace navigation now lives in the global left rail (AppNav): a workspace switcher on top
// with the workspace's pages beneath it. This layout just frames the page content.
export default async function WorkspaceLayout({ children }: WorkspaceLayoutProps) {
  // `h-full` (not `min-h-screen`): the shell's <main> is a fixed-height, scrollable box, so this
  // wrapper must pass that definite height straight through. A `min-h-screen` here left the height
  // chain unresolved, so full-height pages (the document editor) couldn't constrain their own scroll
  // — the whole page scrolled inside <main>, dragging the fixed right rail with it. List pages that
  // overflow still scroll in <main> exactly as before.
  return <div className="h-full bg-background">{children}</div>;
}
