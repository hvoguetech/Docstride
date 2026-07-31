import { ReactNode } from 'react';
import { WorkspaceNavGate } from './workspace-nav-gate';

interface WorkspaceLayoutProps {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}

export default async function WorkspaceLayout({ children, params }: WorkspaceLayoutProps) {
  const { slug } = await params;

  return (
    <div className="min-h-screen bg-background">
      {/* Workspace Navigation (Overview / Team) — hidden on the immersive /docs view. */}
      <WorkspaceNavGate slug={slug} />

      {/* Page content keeps its own container/padding */}
      {children}
    </div>
  );
}
