import { ReactNode } from 'react';

interface WorkspaceLayoutProps {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}

// Workspace navigation now lives in the global left rail (AppNav): a workspace switcher on top
// with the workspace's pages beneath it. This layout just frames the page content.
export default async function WorkspaceLayout({ children }: WorkspaceLayoutProps) {
  return <div className="min-h-screen bg-background">{children}</div>;
}
