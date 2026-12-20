'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Loader2 } from 'lucide-react';
import { DecisionCard, type Decision } from './decision-card';
import { DecisionsAsk } from './decisions-ask';

const SOURCES: Array<{ key: string; label: string }> = [
  { key: '', label: 'All' },
  { key: 'askuserquestion', label: 'In-session' },
  { key: 'spec_mcq', label: 'Spec questions' },
  { key: 'issue_question', label: 'Issue questions' },
  { key: 'proposal', label: 'Proposals' },
];

/** The Decisions history: every option an agent surfaced + the choice a human made, unified across
 *  in-session AskUserQuestion, spec MCQs, and decided proposals. Read-only — this is the capture
 *  read model, populated forward-only as decisions happen. */
export function DecisionsSection({ workspaceId }: { workspaceId?: string } = {}) {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const [source, setSource] = useState('');

  // Workspace-first (atlas #644): scope by workspace when given, else the repo route.
  const { data: repoObj } = useQuery<{ id: string }>({
    queryKey: ['repo', owner, repo],
    enabled: !workspaceId && !!owner && !!repo,
    queryFn: () => apiFetch<{ id: string }>(`/repos/${owner}/${repo}`),
  });
  const scopeId = workspaceId || repoObj?.id;
  const scopeQ = workspaceId ? `workspace_id=${workspaceId}` : `repository_id=${repoObj?.id}`;

  const srcQ = source ? `&source=${source}` : '';
  const { data, isLoading, isError, error } = useQuery<Decision[]>({
    queryKey: ['decisions', scopeId, source],
    enabled: !!scopeId,
    queryFn: () => apiFetch<Decision[]>(`/decisions?${scopeQ}${srcQ}&limit=200`),
  });

  const decisions = data ?? [];

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Every choice made here — the options an agent surfaced and what was picked — captured across
        in-session questions, spec clarifications, and decided proposals.
      </p>

      {owner && repo && <DecisionsAsk owner={owner} repo={repo} />}

      <div className="flex flex-wrap items-center gap-2">
        {SOURCES.map((s) => (
          <Button
            key={s.key}
            variant={source === s.key ? 'secondary' : 'outline'}
            size="sm"
            onClick={() => setSource(s.key)}
          >
            {s.label}
          </Button>
        ))}
      </div>

      {isLoading && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading decisions…
        </div>
      )}
      {isError && (
        <Card className="border-destructive/40">
          <CardContent className="py-4 text-sm text-destructive">
            {(error as Error)?.message || 'Failed to load decisions.'}
          </CardContent>
        </Card>
      )}
      {!isLoading && !isError && decisions.length === 0 && (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No decisions captured yet. They appear here as agents ask questions (AskUserQuestion),
            spec clarifications get answered, and proposals are decided.
          </CardContent>
        </Card>
      )}

      <div className="space-y-2">
        {decisions.map((d) => (
          <DecisionCard key={d.id} d={d} />
        ))}
      </div>
    </div>
  );
}
