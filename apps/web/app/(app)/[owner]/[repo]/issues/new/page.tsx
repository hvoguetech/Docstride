import { requireAuth } from '@/lib/auth';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { CreateIssueForm } from './create-issue-form';

interface NewIssuePageProps {
  params: Promise<{
    owner: string;
    repo: string;
  }>;
}

export default async function NewIssuePage({ params }: NewIssuePageProps) {
  const { owner, repo } = await params;
  // Real signed-in user (redirects to /login if unauthenticated).
  const user = await requireAuth();

  const breadcrumbs = [
    { title: 'Repositories', href: '/repositories' },
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Issues', href: `/${owner}/${repo}/issues` },
    { title: 'New Issue', isCurrentPage: true },
  ];

  return (
    <div className="space-y-6">
      <div className="container mx-auto px-4 py-4">
        <Breadcrumb items={breadcrumbs} />
      </div>

      <div className="container mx-auto px-4 py-6 space-y-6">
        {/* Header */}
        <div>
          <h1 className="text-2xl font-bold">New Issue</h1>
          <p className="text-muted-foreground mt-1">
            Create a new issue to track bugs, feature requests, or other tasks.
          </p>
        </div>

        {/* Form */}
        <CreateIssueForm owner={owner} repo={repo} user={user} />
      </div>
    </div>
  );
}
