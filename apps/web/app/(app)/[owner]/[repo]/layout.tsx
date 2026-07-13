import { ReactNode } from 'react';
import { RepoNav } from '@/components/navigation/main-nav';
import { AssistantShell } from '@/components/workspace/assistant-shell';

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

      {/* Page content + shared Assistant pane (collapsible/resizable, show/hide toggle).
          The shell renders the <main> column; docs opts out (it has its own Spec Agent). */}
      <AssistantShell owner={owner} repo={repo}>
        {children}
      </AssistantShell>
    </div>
  );
}