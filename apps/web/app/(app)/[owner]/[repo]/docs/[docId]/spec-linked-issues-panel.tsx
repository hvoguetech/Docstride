'use client';

import Link from '@/components/app-link';
import { useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { IssueTypeBadge } from '@/components/issue-type-badge';
import { CheckCircle2, ChevronDown, ChevronRight, ListTree } from 'lucide-react';
import { issueHref } from '@/lib/issue-key';

interface LinkedIssue {
  number: number;
  title: string;
  state: string;
  status: string | null;
  type: string | null;
  parent_number: number | null;
}

interface TreeNode extends LinkedIssue {
  children: TreeNode[];
}

// Reverse of the issue→spec link: the issues linked to this spec, as a hierarchy tree.
// Each node lists its issue number and is a clickable link to the issue.
export function SpecLinkedIssuesPanel({
  owner,
  repo,
  docId,
}: {
  owner: string;
  repo: string;
  docId: string;
}) {
  const { data } = useApiQuery<LinkedIssue[]>(
    ['docs', 'linked-issues', owner, repo, docId],
    `/repos/${owner}/${repo}/documents/${docId}/issues`,
  );
  // Expanded by default so linked epics/issues are visible without any extra click;
  // the header toggles collapse to reclaim vertical space above the editor.
  const [open, setOpen] = useState(true);
  const issues = data ?? [];
  if (issues.length === 0) return null;

  // Build the tree: nest under parent_number when that parent is also linked here.
  const byNumber = new Map<number, TreeNode>();
  issues.forEach((i) => byNumber.set(i.number, { ...i, children: [] }));
  const roots: TreeNode[] = [];
  issues.forEach((i) => {
    const node = byNumber.get(i.number)!;
    if (i.parent_number != null && byNumber.has(i.parent_number)) {
      byNumber.get(i.parent_number)!.children.push(node);
    } else {
      roots.push(node);
    }
  });

  return (
    <Card>
      <CardHeader className="pb-3">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="flex w-full items-center gap-1.5 text-left"
        >
          {open ? (
            <ChevronDown className="h-4 w-4 shrink-0 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-4 w-4 shrink-0 text-muted-foreground" />
          )}
          <ListTree className="h-4 w-4 shrink-0 text-muted-foreground" />
          <CardTitle className="text-sm font-semibold">Linked issues ({issues.length})</CardTitle>
        </button>
      </CardHeader>
      {open && (
        <CardContent className="space-y-0.5">
          {roots.map((n) => (
            <IssueNode key={n.number} node={n} owner={owner} repo={repo} depth={0} />
          ))}
        </CardContent>
      )}
    </Card>
  );
}

function IssueNode({
  node,
  owner,
  repo,
  depth,
}: {
  node: TreeNode;
  owner: string;
  repo: string;
  depth: number;
}) {
  const closed = node.state === 'closed';
  return (
    <div>
      <Link
        href={issueHref(owner, repo, node.number, node.title)}
        title={`#${node.number} ${node.title}`}
        className="flex items-center gap-1.5 rounded-md px-1.5 py-1 text-xs hover:bg-muted"
        style={{ paddingLeft: `${depth * 14 + 6}px` }}
      >
        {closed && <CheckCircle2 className="h-3 w-3 shrink-0 text-emerald-600" />}
        <span className="shrink-0 font-mono text-muted-foreground">#{node.number}</span>
        <span className={`truncate ${closed ? 'text-muted-foreground line-through' : ''}`}>
          {node.title}
        </span>
        <IssueTypeBadge type={node.type} hideTask className="ml-auto shrink-0" />
        {!closed && node.status && node.status !== 'open' && (
          <span className="shrink-0 rounded bg-muted px-1 text-[10px] text-muted-foreground">
            {node.status}
          </span>
        )}
      </Link>
      {node.children.map((c) => (
        <IssueNode key={c.number} node={c} owner={owner} repo={repo} depth={depth + 1} />
      ))}
    </div>
  );
}
