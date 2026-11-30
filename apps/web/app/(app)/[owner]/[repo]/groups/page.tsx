'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { RepoPage, RepoSearch, RepoTab, RepoStats, RepoEmpty } from '@/components/shell/repo-page';
import { GroupsTreeView, CreateGroupDialog, collectGroupKinds } from './groups-tree-view';
import {
  Boxes,
  Target,
  GitBranch,
  Calendar,
  Layers,
  CheckCircle2,
  Circle,
  Loader2,
} from 'lucide-react';


// Map API tree node to the shape expected by the UI
function mapApiTreeNode(node: any): any {
  return {
    id: node.id,
    name: node.name,
    description: node.description || '',
    kind: node.kind || 'feature',
    color: node.color || '#3B82F6',
    state: node.state || 'open',
    position: node.position ?? 0,
    path: node.path || '',
    parentId: node.parent_id ?? node.parentId ?? null,
    issueCount: node.issue_count ?? node.issueCount ?? 0,
    openIssueCount: node.issue_count_open ?? node.open_issue_count ?? node.openIssueCount ?? 0,
    children: (node.children || []).map(mapApiTreeNode),
  };
}

export default function GroupsPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const { data: apiTree, loading, error } = useApi<any[]>(`/repos/${owner}/${repo}/groups/tree`);
  const [searchQuery, setSearchQuery] = useState('');
  const [kindFilter, setKindFilter] = useState<string>('all');

  // Real API data only - empty when the API returns nothing.
  const allGroups: any[] = Array.isArray(apiTree) ? apiTree.map(mapApiTreeNode) : [];  // real data only

  // Filter groups recursively
  function filterGroups(items: any[]): any[] {
    return items.reduce((acc: any[], g: any) => {
      const matchesSearch = !searchQuery || g.name.toLowerCase().includes(searchQuery.toLowerCase());
      const matchesKind = kindFilter === 'all' || g.kind === kindFilter;
      const filteredChildren = filterGroups(g.children || []);
      if (matchesSearch && matchesKind) {
        acc.push({ ...g, children: filteredChildren });
      } else if (filteredChildren.length > 0) {
        acc.push({ ...g, children: filteredChildren });
      }
      return acc;
    }, []);
  }

  const groups = filterGroups(allGroups);

  // Compute stats recursively
  function countAll(items: typeof groups): { total: number; issues: number; open: number; closed: number } {
    let total = 0;
    let issues = 0;
    let open = 0;
    for (const g of items) {
      total += 1;
      issues += g.issueCount;
      open += g.openIssueCount;
      const childStats = countAll(g.children);
      total += childStats.total;
    }
    return { total, issues, open, closed: issues - open };
  }

  const stats = countAll(groups);
  const kinds = collectGroupKinds(allGroups);
  // Groups of each kind (anywhere in the tree), for the tab counts.
  function countKind(items: any[], kind: string): number {
    return items.reduce((n, g) => n + (kind === 'all' || g.kind === kind ? 1 : 0) + countKind(g.children || [], kind), 0);
  }

  return (
    <RepoPage
      owner={owner}
      repo={repo}
      tab="groups"
      icon={Boxes}
      title="Groups"
      actions={<CreateGroupDialog owner={owner} repo={repo} groups={groups} inHeader />}
      toolbar={<RepoSearch value={searchQuery} onChange={setSearchQuery} placeholder="Search groups" />}
      tabs={
        <>
          {['all', ...kinds].map((k) => (
            <RepoTab
              key={k}
              active={kindFilter === k}
              onClick={() => setKindFilter(k)}
              label={k === 'all' ? 'All' : k.charAt(0).toUpperCase() + k.slice(1)}
              count={loading ? null : countKind(allGroups, k)}
            />
          ))}
        </>
      }
    >
      <p className="mb-3 text-[12.5px] text-muted-foreground">
        Organize issues into a flexible hierarchy by type — services, components, features, and more.
      </p>

      {error && (
        <p role="alert" className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-700 dark:border-red-900 dark:bg-red-950/30 dark:text-red-300">
          Failed to load groups: {error}
        </p>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      ) : allGroups.length === 0 ? (
        <RepoEmpty icon={Boxes} title="No groups yet" action={<CreateGroupDialog owner={owner} repo={repo} groups={groups} />}>
          Create your first group to start organizing issues by type — services, components, and more.
        </RepoEmpty>
      ) : (
        <>
          <RepoStats
            items={[
              { label: 'Groups', value: stats.total, hint: `${groups.length} top-level`, icon: Layers },
              { label: 'Issues', value: stats.issues, hint: 'across all groups', icon: GitBranch },
              { label: 'Open', value: stats.open, hint: 'need attention', icon: Circle, tone: 'text-green-600 dark:text-green-400' },
              {
                label: 'Progress',
                value: `${stats.issues > 0 ? Math.round((stats.closed / stats.issues) * 100) : 0}%`,
                hint: `${stats.closed} of ${stats.issues} closed`,
                icon: CheckCircle2,
                tone: 'text-primary',
              },
            ]}
          />
          {groups.length === 0 ? (
            <RepoEmpty icon={Target} title="No groups found">Try another search or type.</RepoEmpty>
          ) : (
            <GroupsTreeView groups={groups} owner={owner} repo={repo} />
          )}
        </>
      )}
    </RepoPage>
  );
}
