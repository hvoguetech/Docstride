import { ReactNode } from 'react';
import { RepoNav } from '@/components/navigation/main-nav';

interface RepoLayoutProps {
  children: ReactNode;
  params: Promise<{
    owner: string;
    repo: string;
  }>;
}

export default async function RepoLayout({ children, params }: RepoLayoutProps) {
  const { owner, repo } = await params;

  return (
    <div className="flex min-h-[calc(100vh-4rem)] bg-background">
      {/* Repository Navigation — collapsible left rail */}
      <RepoNav owner={owner} repo={repo} />

      {/* Page Content */}
      <main className="min-w-0 flex-1">
        <div className="container mx-auto px-4 py-6">
          {children}
        </div>
      </main>
    </div>
  );
}