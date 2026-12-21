'use client';

import { useParams } from 'next/navigation';
import Link from '@/components/app-link';
import { Breadcrumb } from '@/components/navigation/breadcrumb';
import { RequirementsCoverageBoard } from '@/components/requirements-coverage-board';
import { ArrowLeft } from 'lucide-react';

export default function DocumentCoveragePage() {
  const { owner, repo, docId } = useParams<{ owner: string; repo: string; docId: string }>();

  const breadcrumbs = [
    { title: owner, href: `/${owner}` },
    { title: repo, href: `/${owner}/${repo}` },
    { title: 'Documents', href: `/${owner}/${repo}/docs` },
    { title: 'Requirements Coverage', isCurrentPage: true },
  ];

  return (
    <div className="min-h-screen bg-background">
      <div className="container mx-auto px-4 py-4 max-w-4xl">
        <Breadcrumb items={breadcrumbs} />

        <div className="flex items-center justify-between mt-4 mb-4">
          <div>
            <h1 className="text-xl font-semibold">Requirements Coverage</h1>
            <p className="text-sm text-muted-foreground">
              Which PRD clauses have a passing test with teeth, merged into trunk — spec → test → merged.
            </p>
          </div>
          <Link href={`/${owner}/${repo}/docs/${docId}`}
                className="flex items-center gap-1.5 text-sm rounded-md border px-3 py-1.5 hover:bg-muted transition-colors">
            <ArrowLeft className="h-4 w-4" /> Back to spec
          </Link>
        </div>

        <RequirementsCoverageBoard owner={owner} repo={repo} docId={docId} />
      </div>
    </div>
  );
}
