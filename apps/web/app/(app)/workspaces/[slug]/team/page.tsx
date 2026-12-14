'use client';

/**
 * Members & teams — a workspace page of its own (opened from the main sidebar), not a settings page.
 * Two tabs: Teams (every team, configure icon/name/description/role/members) and Members (who is in
 * the workspace, their roles, agents and invitations). Members is the first tab; Teams is kept in the URL (?tab=teams).
 */

import { Suspense, useCallback, useEffect, useState } from 'react';
import { useParams, usePathname, useRouter, useSearchParams } from 'next/navigation';
import { useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { RepoTab } from '@/components/shell/repo-page';
import { Users, Users2, User, Bot, Plus } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { TeamsTab } from './teams-tab';
import { CreateAgentDialog, MembersTab } from './members-tab';

export default function MembersAndTeamsPage() {
  // useSearchParams needs a Suspense boundary for the static shell.
  return <Suspense><MembersAndTeams /></Suspense>;
}

function MembersAndTeams() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const tab = search.get('tab') === 'teams' ? 'teams' : 'members';
  const setTab = (t: 'teams' | 'members') => router.replace(t === 'members' ? pathname : `${pathname}?tab=teams`, { scroll: false });

  const { user } = useCurrentUser();
  const me = user?.username ?? null;
  const { data: members, refetch: refetchMembers } = useApi<{ username: string; role: string }[]>(`/workspaces/${slug}/members`);
  const myRole = members?.find((m) => m.username === me)?.role;
  const canManage = myRole === 'owner' || myRole === 'admin';

  const [teamCount, setTeamCount] = useState<number | null>(null);
  const { data: teamList } = useApi<unknown[]>(`/workspaces/${slug}/teams`);
  useEffect(() => { if (teamList && teamCount === null) setTeamCount(teamList.length); }, [teamList, teamCount]);
  const onCount = useCallback((n: number) => setTeamCount(n), []);
  const [createOpen, setCreateOpen] = useState(false);
  const [agentOpen, setAgentOpen] = useState(false);
  const [membersTick, setMembersTick] = useState(0);

  return (
    <div className="flex min-h-full flex-col bg-card">
      <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
        <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
          <Users aria-hidden className="h-[18px] w-[18px] text-primary" />
          Members &amp; teams
        </h1>
      </header>

      <div role="tablist" aria-label="Members and teams" className="flex h-[42px] shrink-0 items-stretch gap-0.5 border-b border-border px-3">
        <RepoTab active={tab === 'members'} onClick={() => setTab('members')} icon={User} label="Members" count={members ? members.length : null} />
        <RepoTab active={tab === 'teams'} onClick={() => setTab('teams')} icon={Users2} label="Teams" count={teamCount} />
        {/* Create agent — only on the Members tab (agents are members). */}
        {canManage && tab === 'members' && (
          <TooltipProvider delayDuration={150}>
            <Tooltip>
              <TooltipTrigger asChild>
                <button type="button" onClick={() => setAgentOpen(true)} aria-label="Create agent"
                  className="ml-auto inline-flex h-8 shrink-0 items-center gap-0.5 self-center rounded-lg px-2 border border-border bg-card text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                  <Plus aria-hidden className="h-3.5 w-3.5" />
                  <Bot aria-hidden className="h-4 w-4" />
                </button>
              </TooltipTrigger>
              <TooltipContent side="bottom">Create agent</TooltipContent>
            </Tooltip>
          </TooltipProvider>
        )}
      </div>

      {tab === 'teams' ? (
        <TeamsTab slug={slug} me={me} canManage={canManage} createOpen={createOpen} setCreateOpen={setCreateOpen} onCount={onCount} />
      ) : (
        <div className="flex-1 px-4 pb-6 pt-4">
          <MembersTab slug={slug} refreshKey={membersTick} />
        </div>
      )}

      <CreateAgentDialog slug={slug} open={agentOpen} onClose={() => setAgentOpen(false)}
        onCreated={() => { setMembersTick((t) => t + 1); void refetchMembers(); }} />
    </div>
  );
}
