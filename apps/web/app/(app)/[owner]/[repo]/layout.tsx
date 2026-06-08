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
    <div className="min-h-screen bg-background">
      {/* Repository Navigation */}
      <div className="container mx-auto px-4">
        <RepoNav owner={owner} repo={repo} />
      </div>

      {/* Page Content */}
      <div className="container mx-auto px-4 py-6">
        {children}
      </div>
    </div>
  );
}