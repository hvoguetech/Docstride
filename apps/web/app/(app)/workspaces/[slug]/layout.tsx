import { ReactNode } from 'react';
import { WorkspaceNav } from '@/components/navigation/main-nav';

interface WorkspaceLayoutProps {
  children: ReactNode;
  params: Promise<{ slug: string }>;
}

export default async function WorkspaceLayout({ children, params }: WorkspaceLayoutProps) {
  const { slug } = await params;

  return (
    <div className="min-h-screen bg-background">
      {/* Workspace Navigation (Overview / Team) */}
      <div className="container mx-auto px-4">
        <WorkspaceNav slug={slug} />
      </div>

      {/* Page content keeps its own container/padding */}
      {children}
    </div>
  );
}
