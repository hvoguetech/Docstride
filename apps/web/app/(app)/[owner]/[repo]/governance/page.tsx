'use client';

/**
 * Repo Governance → redirects to the workspace Governance surface (atlas #645). Governance is
 * workspace-scoped now: proposals + decisions are unioned across the workspace's repos there. Directions
 * was dropped from the surface (low-signal telemetry-mined list; the capture + the get_prior_directions
 * MCP stay, they're just no longer surfaced here). A repo with no workspace falls back to a minimal
 * repo-scoped proposals/decisions view (no directions).
 */

import { useEffect } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Loader2, ShieldCheck } from 'lucide-react';
import { ProposalsSection } from '@/components/governance/proposals-section';
import { DecisionsSection } from '@/components/governance/decisions-section';

export default function GovernancePage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();

  const { data: repoObj, isLoading: repoLoading } = useQuery<{ workspace_id: string | null }>({
    queryKey: ['repo', owner, repo],
    queryFn: () => apiFetch<{ workspace_id: string | null }>(`/repos/${owner}/${repo}`),
  });
  const { data: wsData } = useQuery<{ workspaces: { id: string; slug: string }[] }>({
    queryKey: ['workspaces-nav'],
    queryFn: () => apiFetch<{ workspaces: { id: string; slug: string }[] }>(`/workspaces`),
  });

  const slug = repoObj?.workspace_id
    ? wsData?.workspaces.find((w) => w.id === repoObj.workspace_id)?.slug
    : undefined;

  useEffect(() => {
    if (slug) router.replace(`/workspaces/${slug}/governance`);
  }, [slug, router]);

  if (repoLoading) {
    return (
      <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Loading…
      </div>
    );
  }

  // Has a workspace → Governance lives there; redirecting.
  if (repoObj?.workspace_id) {
    return (
      <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
        <Loader2 className="h-4 w-4 animate-spin" /> Governance moved to the workspace — redirecting…
      </div>
    );
  }

  // Repo with no workspace — minimal repo-scoped fallback (proposals + decisions; no directions).
  return (
    <div className="space-y-6">
      <h1 className="flex items-center gap-2 text-2xl font-bold">
        <ShieldCheck className="h-6 w-6" /> Governance
      </h1>
      <div className="space-y-8">
        <ProposalsSection />
        <DecisionsSection />
      </div>
    </div>
  );
}
