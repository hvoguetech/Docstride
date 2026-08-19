'use client';

/**
 * Workspace Governance (atlas #644) — workspace-scoped "agents propose, humans decide". Approve this
 * workspace's pending proposals (e.g. dedup_merge / conflict_resolution from the glossary tools, which
 * are now workspace-scoped) and review the decisions made. The repo-scoped Governance page still exists
 * for repo-owned proposals; directions stay repo-scoped for now.
 */

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { ShieldCheck, Inbox, GitBranch } from 'lucide-react';
import { Tabs, TabsList, TabsTrigger, TabsContent } from '@/components/ui/tabs';
import { ProposalsSection } from '@/components/governance/proposals-section';
import { DecisionsSection } from '@/components/governance/decisions-section';

export default function WorkspaceGovernancePage() {
  const { slug } = useParams<{ slug: string }>();
  const [tab, setTab] = useState('decide');
  const { data: ws } = useQuery<{ id: string }>({
    queryKey: ['workspace', slug],
    enabled: !!slug,
    queryFn: () => apiFetch<{ id: string }>(`/workspaces/${slug}`),
  });
  const workspaceId = ws?.id;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold">
          <ShieldCheck className="h-6 w-6" /> Governance
        </h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Agents propose and surface options; humans decide. Approve this workspace&apos;s pending
          proposals (glossary merges, conflict resolutions, …) and review the decisions made.
        </p>
      </div>

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList>
          <TabsTrigger value="decide" className="gap-1.5"><Inbox className="h-4 w-4" /> Decide</TabsTrigger>
          <TabsTrigger value="decisions" className="gap-1.5"><GitBranch className="h-4 w-4" /> Decisions</TabsTrigger>
        </TabsList>
        <TabsContent value="decide" className="mt-4">
          {workspaceId
            ? <ProposalsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>
        <TabsContent value="decisions" className="mt-4">
          {workspaceId
            ? <DecisionsSection workspaceId={workspaceId} />
            : <p className="text-sm text-muted-foreground">Loading…</p>}
        </TabsContent>
      </Tabs>
    </div>
  );
}
