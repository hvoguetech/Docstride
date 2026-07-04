'use client';

import { useState, useRef } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { useQueryClient } from '@tanstack/react-query';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { queryKeys } from '@/lib/query-keys';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { Button } from '@/components/ui/button';
import { DocumentEditor } from './document-editor';
import { DocsSidebar } from '../docs-sidebar';
import { TransferOwnerDialog } from './transfer-owner-dialog';
import { SpecAgentPane } from './spec-agent-pane';
import { Loader2, FileText, PanelLeftClose, PanelLeftOpen, Sparkles, Rocket, Target } from 'lucide-react';

interface ApiRevision {
  id: string;
  revision_number: number;
  editor_id: string;
  title: string;
  content_text?: string;
  content?: string;
  summary: string;
  created_at: string;
}

interface ApiDocument {
  id: string;
  title: string;
  folder_id: string | null;
  folder_name?: string | null;
  author_id: string;
  current_revision?: ApiRevision | null;
  revisions?: ApiRevision[];
  is_locked?: boolean;
  locked_by_username?: string | null;
  locked_at?: string | null;
  lock_reason?: string | null;
  review_status?: string | null;
  readiness?: string | null;
  workspace_id?: string | null;
  created_at: string;
  updated_at: string;
}

// Mock document data (fallback)
const mockDocument = {
  id: 'doc-1',
  title: 'Getting Started Guide',
  folderId: 'folder-4' as string | null,
  folderName: 'User Guides' as string | null,
  workspaceId: null as string | null,
  author: { username: 'alice', avatarUrl: null },
  currentRevision: {
    id: 'rev-5',
    revisionNumber: 5,
    editorId: 'alice',
    title: 'Getting Started Guide',
    contentText: `# Getting Started

Welcome to our project! This guide will help you get up and running quickly.

## Prerequisites

Before you begin, make sure you have the following installed:

- **Node.js** (v18 or higher)
- **npm** or **yarn** package manager
- **Git** for version control
- A code editor (we recommend VS Code)

## Installation

Clone the repository and install dependencies:

\`\`\`bash
git clone https://github.com/example/project.git
cd project
npm install
\`\`\`

## Configuration

Create a \`.env.local\` file in the root of your project:

\`\`\`bash
DATABASE_URL=postgresql://localhost:5432/mydb
API_KEY=your-api-key-here
\`\`\`

## Running the Development Server

Start the development server with:

\`\`\`bash
npm run dev
\`\`\`

Open [http://localhost:3000](http://localhost:3000) in your browser to see the application.

## Project Structure

The project is organized as follows:

1. \`/app\` - Next.js app router pages
2. \`/components\` - Reusable React components
3. \`/lib\` - Utility functions and shared code
4. \`/public\` - Static assets

## Troubleshooting

If you encounter issues:

- Make sure all dependencies are installed: \`npm install\`
- Clear the Next.js cache: \`rm -rf .next\`
- Check that your environment variables are set correctly
- Ensure your Node.js version is compatible

> If problems persist, please open an issue on GitHub or reach out in the team Slack channel.

## Next Steps

Once you have the project running, check out the [API Reference](/docs/doc-3) and the [Contributing Guidelines](/docs/doc-5) to learn how to contribute.

---

*Last updated by alice - January 20, 2024*`,
    summary: 'Added troubleshooting section and project structure overview',
    createdAt: '2024-01-20T14:30:00Z',
  },
  createdAt: '2024-01-08T10:00:00Z',
  updatedAt: '2024-01-20T14:30:00Z',
  isLocked: false,
  lockedByUsername: null as string | null,
  lockedAt: null as string | null,
  lockReason: null as string | null,
  reviewStatus: null as string | null,
  readiness: 'draft' as string | null,
  revisions: [
    {
      id: 'rev-5',
      revisionNumber: 5,
      editorId: 'alice',
      editor: { username: 'alice', avatarUrl: null },
      title: 'Getting Started Guide',
      content: `# Getting Started\n\nWelcome to our project! This guide covers prerequisites, installation, configuration, and troubleshooting.\n\n## Prerequisites\n\n- **Node.js** (v18 or higher)\n- **npm** or **yarn**\n- **Git**\n\n## Installation\n\n\`\`\`bash\ngit clone https://github.com/example/project.git\ncd project\nnpm install\n\`\`\`\n\n## Troubleshooting\n\n- Clear the cache: \`rm -rf .next\`\n- Reinstall dependencies: \`npm install\``,
      summary: 'Added troubleshooting section and project structure overview',
      createdAt: '2024-01-20T14:30:00Z',
    },
    {
      id: 'rev-4',
      revisionNumber: 4,
      editorId: 'charlie',
      editor: { username: 'charlie', avatarUrl: null },
      title: 'Getting Started Guide',
      content: `# Getting Started\n\nWelcome to our project! This guide will help you get up and running.\n\n## Prerequisites\n\n- Node.js (v18+)\n- npm or yarn\n- Git\n\n## Installation\n\n\`\`\`bash\ngit clone https://github.com/example/project.git\nnpm install\n\`\`\`\n\n## Configuration\n\nCreate a \`.env.local\` file with your database URL and API key.`,
      summary: 'Updated configuration section with environment variables',
      createdAt: '2024-01-19T11:00:00Z',
    },
    {
      id: 'rev-3',
      revisionNumber: 3,
      editorId: 'bob',
      editor: { username: 'bob', avatarUrl: null },
      title: 'Getting Started Guide',
      content: `# Getting Started\n\nWelcome to the project.\n\n## Installation\n\n\`\`\`bash\ngit clone https://github.com/example/project.git\nnpm install\n\`\`\`\n\n## Running the Dev Server\n\n\`\`\`bash\nnpm run dev\n\`\`\``,
      summary: 'Added development server instructions',
      createdAt: '2024-01-16T16:20:00Z',
    },
    {
      id: 'rev-2',
      revisionNumber: 2,
      editorId: 'alice',
      editor: { username: 'alice', avatarUrl: null },
      title: 'Getting Started Guide',
      content: `# Getting Started\n\nWelcome to the project.\n\n## Installation\n\nClone the repo and run \`npm install\`.`,
      summary: 'Expanded installation instructions with code example',
      createdAt: '2024-01-12T09:45:00Z',
    },
    {
      id: 'rev-1',
      revisionNumber: 1,
      editorId: 'alice',
      editor: { username: 'alice', avatarUrl: null },
      title: 'Getting Started Guide',
      content: `# Getting Started\n\nWelcome to the project. More content coming soon.`,
      summary: 'Initial version',
      createdAt: '2024-01-08T10:00:00Z',
    },
  ],
};

function mapApiDocument(d: ApiDocument, docId: string): typeof mockDocument {
  const currentRevision = d.current_revision
    ? {
        id: d.current_revision.id,
        revisionNumber: d.current_revision.revision_number,
        editorId: d.current_revision.editor_id,
        title: d.current_revision.title || d.title,
        contentText: d.current_revision.content_text || d.current_revision.content || '',
        summary: d.current_revision.summary || '',
        createdAt: d.current_revision.created_at,
      }
    : mockDocument.currentRevision;

  const revisions = (d.revisions || []).map((r) => ({
    id: r.id,
    revisionNumber: r.revision_number,
    editorId: r.editor_id,
    editor: { username: r.editor_id || 'unknown', avatarUrl: null },
    title: r.title || d.title,
    content: r.content_text || r.content || '',
    summary: r.summary || '',
    createdAt: r.created_at,
  }));

  return {
    id: d.id || docId,
    title: d.title,
    folderId: d.folder_id || null,
    folderName: d.folder_name || null,
    workspaceId: d.workspace_id ?? null,
    author: { username: d.author_id || 'unknown', avatarUrl: null },
    currentRevision,
    isLocked: d.is_locked ?? false,
    lockedByUsername: d.locked_by_username ?? null,
    lockedAt: d.locked_at ?? null,
    lockReason: d.lock_reason ?? null,
    reviewStatus: d.review_status ?? null,
    readiness: d.readiness ?? 'draft',
    createdAt: d.created_at,
    updatedAt: d.updated_at,
    revisions: revisions.length > 0 ? revisions : mockDocument.revisions,
  };
}

export default function DocumentPage() {
  const params = useParams<{ owner: string; repo: string; docId: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const docId = params.docId;
  const router = useRouter();
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [agentOpen, setAgentOpen] = useState(true);
  const [creatingRelease, setCreatingRelease] = useState(false);
  const [releaseError, setReleaseError] = useState<string | null>(null);
  const queryClient = useQueryClient();

  // Create a release FROM this spec: the backend seeds the name from the spec, attaches
  // the spec's section-linked issues as the release's scope, and links this doc as the
  // release's reference. Then jump to the new release.
  const createReleaseFromSpec = async () => {
    if (creatingRelease) return;
    setCreatingRelease(true);
    setReleaseError(null);
    try {
      const rel = await apiFetch<{ id: string }>(`/repos/${owner}/${repo}/releases`, {
        method: 'POST',
        body: JSON.stringify({ spec_document_id: docId }),
      });
      router.push(`/${owner}/${repo}/releases/${rel.id}`);
    } catch (e: any) {
      setReleaseError(e?.message || 'Failed to create release from spec');
      setCreatingRelease(false);
    }
  };
  const [treeWidth, setTreeWidth] = useState(264);
  const [agentWidth, setAgentWidth] = useState(400);
  const dragging = useRef(false);
  const startDrag = (kind: 'tree' | 'agent') => (e: React.MouseEvent) => {
    e.preventDefault();
    dragging.current = true;
    const startX = e.clientX;
    const startTree = treeWidth, startAgent = agentWidth;
    const onMove = (ev: MouseEvent) => {
      const dx = ev.clientX - startX;
      if (kind === 'tree') setTreeWidth(Math.min(560, Math.max(180, startTree + dx)));
      else setAgentWidth(Math.min(720, Math.max(300, startAgent - dx)));
    };
    const onUp = () => {
      dragging.current = false;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.document.body.style.userSelect = '';
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.document.body.style.userSelect = 'none';
  };

  // TanStack Query so readiness-gate mutations can invalidate and refresh this doc.
  const { data: apiDoc, isLoading: loading } = useApiQuery<ApiDocument>(
    queryKeys.docs.detail(owner, repo, docId),
    `/repos/${owner}/${repo}/documents/${docId}`,
  );

  // Real logged-in user (used e.g. for the reviewer banner), not a hardcoded mock.
  const { data: currentUser } = useApiQuery<any>(queryKeys.auth.me(), '/auth/me');

  // Real API data only — a missing/invalid doc shows a not-found state (no mock fallback).
  const document = apiDoc ? mapApiDocument(apiDoc, docId) : null;

  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
    { title: document?.title || 'Loading...', isCurrentPage: true },
  ];

  return (
    <div className="relative left-1/2 right-1/2 -ml-[50vw] -mr-[50vw] w-screen -mt-6 h-[calc(100vh-7rem)] flex bg-background overflow-hidden border-t">
      {/* Left: explorer tree (collapsible). The tree's doc links navigate in-place. */}
      {sidebarOpen && (
        <>
          <aside style={{ width: treeWidth }} className="hidden md:flex flex-col shrink-0 bg-muted/10 overflow-y-auto p-3">
            <DocsSidebar owner={owner} repo={repo} activeDocId={docId} />
          </aside>
          <div onMouseDown={startDrag('tree')} className="hidden md:block w-1 shrink-0 cursor-col-resize bg-border hover:bg-primary/40 transition-colors" title="Drag to resize" />
        </>
      )}

      {/* Center: the document */}
      <div className="flex-1 min-w-0 flex flex-col overflow-hidden">
        <div className="flex items-center gap-2 px-4 py-2 border-b shrink-0">
          <Button
            variant="ghost" size="sm" className="h-8 w-8 p-0 shrink-0"
            onClick={() => setSidebarOpen((v) => !v)}
            title={sidebarOpen ? 'Hide explorer' : 'Show explorer'}
          >
            {sidebarOpen ? <PanelLeftClose className="h-4 w-4" /> : <PanelLeftOpen className="h-4 w-4" />}
          </Button>
          <div className="min-w-0 flex-1"><Breadcrumb items={breadcrumbs} /></div>
          {document && (
            <Button asChild variant="ghost" size="sm" className="h-8 shrink-0" title="Requirements coverage (spec → test → merged)">
              <Link href={`/${owner}/${repo}/docs/${docId}/requirements-coverage`}>
                <Target className="h-4 w-4 mr-1.5" /> Coverage
              </Link>
            </Button>
          )}
          {document && (
            <Button
              variant="ghost" size="sm" className="h-8 shrink-0"
              onClick={createReleaseFromSpec}
              disabled={creatingRelease}
              title={releaseError || 'Create a release from this spec (attaches its section-linked issues)'}
            >
              {creatingRelease ? <Loader2 className="h-4 w-4 mr-1.5 animate-spin" /> : <Rocket className="h-4 w-4 mr-1.5" />}
              Release from spec
            </Button>
          )}
          {document && <TransferOwnerDialog owner={owner} repo={repo} docId={docId} />}
          <Button
            variant={agentOpen ? 'secondary' : 'ghost'} size="sm" className="h-8 shrink-0"
            onClick={() => setAgentOpen((v) => !v)}
            title={agentOpen ? 'Hide Spec Agent' : 'Show Spec Agent'}
          >
            <Sparkles className="h-4 w-4 mr-1.5" /> Agent
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto">
          {loading && (
            <div className="flex items-center justify-center py-12">
              <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
            </div>
          )}

          {!loading && !document && (
            <div className="px-4 py-16 flex flex-col items-center text-center">
              <div className="h-14 w-14 rounded-full bg-muted flex items-center justify-center mb-4">
                <FileText className="h-7 w-7 text-muted-foreground" />
              </div>
              <h2 className="text-lg font-semibold mb-1">Document not found</h2>
              <p className="text-sm text-muted-foreground mb-4 max-w-sm">
                This document doesn&apos;t exist or may have been removed.
              </p>
              <Link href={`/${owner}/${repo}/docs`} className="text-sm rounded-md border px-3 py-1.5 hover:bg-muted transition-colors">
                Back to Documents
              </Link>
            </div>
          )}

          {!loading && document && (
            <DocumentEditor
              key={document.currentRevision.id}
              document={document}
              owner={owner}
              repo={repo}
              user={currentUser || null}
              fullWidth
            />
          )}
        </div>
      </div>

      {/* Right: Spec Agent (collapsible) */}
      {agentOpen && !loading && document && (
        <div onMouseDown={startDrag('agent')} className="hidden lg:block w-1 shrink-0 cursor-col-resize bg-border hover:bg-primary/40 transition-colors" title="Drag to resize" />
      )}
      {agentOpen && !loading && document && (
        <aside style={{ width: agentWidth }} className="hidden lg:flex flex-col shrink-0 border-l bg-background overflow-hidden">
          <SpecAgentPane
            owner={owner}
            repo={repo}
            docId={docId}
            currentContent={document.currentRevision.contentText}
            isLocked={!!document.isLocked}
            onApplied={() => queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, docId) })}
          />
        </aside>
      )}
    </div>
  );
}
