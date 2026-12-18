import { ReactNode } from 'react';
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
    // The repo's surfaces (Issues, Board, Releases…) live in the main rail's Repositories section
    // (Linear-style), so there's no second per-repo rail here anymore.
    <div className="flex h-full min-h-full">
      {/* Page content + shared Assistant pane (collapsible/resizable, show/hide toggle).
          The shell renders the <main> column; docs opts out (it has its own Spec Agent). */}
      <AssistantShell owner={owner} repo={repo}>
        {children}
      </AssistantShell>
    </div>
  );
}