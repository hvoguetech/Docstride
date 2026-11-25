'use client';

/**
 * Dashboard — the workspace home (and the post-login landing). Reachable from the rail's Workspace
 * section (above Documents). It resolves the active workspace itself (remembered → owned → first),
 * like /documents does, so its href can stay workspace-agnostic.
 *
 * Content: your Repositories (open one → its issues, boards & specs) and the workspace's most
 * recent Documents. The "How it works" explainer only shows while the workspace is still being set
 * up (no repositories or no documents yet); once both exist it steps aside for the real overview.
 */

import { useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { openNewProject } from '@/lib/new-project-events';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { relativeTime } from '@/lib/relative-time';
import { Card } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { FileText, FolderGit2, ArrowRight, Sparkles, Plus } from 'lucide-react';
import { HowItWorksFlow } from './how-it-works-flow';

const ACTIVE_WS_KEY = 'settings.workspaceSlug';

interface Ws { slug: string; name?: string; owner_id?: string }
interface Repo { id: string; name: string; owner?: { username?: string } | null; description?: string | null; updated_at?: string }
interface DocRow { id: string; title: string; updated_at: string; status: string }
interface ListingResponse { documents: DocRow[]; total: number }

const STATUS_PILL: Record<string, { label: string; badge: string }> = {
  draft:     { label: 'Draft',     badge: 'pill-muted' },
  in_review: { label: 'In review', badge: 'pill-warn' },
  approved:  { label: 'Approved',  badge: 'pill-ok' },
  indexed:   { label: 'Indexed',   badge: 'pill-info' },
};
const statusPill = (s: string) => STATUS_PILL[s] ?? STATUS_PILL.draft;

function initials(name?: string | null) {
  if (!name) return '?';
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || name[0].toUpperCase();
}

export default function DashboardPage() {
  const { user } = useCurrentUser();
  const [slug, setSlug] = useState<string | null>(null);

  // Resolve the active workspace the same way the shell/documents do: remembered → owned → first.
  const { data: wsData } = useQuery<{ workspaces: Ws[] }>({
    queryKey: ['dash-workspaces'],
    queryFn: () => apiFetch('/workspaces'),
    retry: false,
  });
  const workspaces = useMemo(() => wsData?.workspaces ?? [], [wsData]);

  useEffect(() => {
    if (!workspaces.length || slug) return;
    let saved = '';
    try { saved = localStorage.getItem(ACTIVE_WS_KEY) || ''; } catch { /* ignore */ }
    const owned = user?.id ? workspaces.find((w) => w.owner_id === user.id) : undefined;
    const pick = workspaces.find((w) => w.slug === saved) || owned || workspaces[0];
    if (pick) setSlug(pick.slug);
  }, [workspaces, user?.id, slug]);

  const { data: reposResp, isLoading: rLoading } = useQuery<{ repositories: Repo[] }>({
    queryKey: ['dash-repos'],
    queryFn: () => apiFetch('/repos?limit=100'),
    retry: false,
  });
  const { data: listing, isLoading: dLoading } = useQuery<ListingResponse>({
    queryKey: ['dash-docs', slug],
    queryFn: () => apiFetch(`/workspaces/${slug}/documents/listing`),
    enabled: !!slug,
    retry: false,
  });

  const wsName = workspaces.find((w) => w.slug === slug)?.name || slug || 'Workspace';
  const repoList = (reposResp?.repositories ?? []).filter((r) => r.owner?.username);
  const docs = useMemo(() => (listing?.documents ?? []).slice(0, 6), [listing]);
  const loading = !slug || rLoading || dLoading;

  // Signed in but no workspace at all — the shell routes here to /onboarding, but guard anyway.
  if (wsData && workspaces.length === 0) {
    return (
      <div className="container mx-auto px-4 py-16 text-center">
        <span className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10 text-primary"><Sparkles className="h-6 w-6" /></span>
        <h3 className="text-lg font-semibold">Set up your workspace</h3>
        <p className="mx-auto mt-1 max-w-sm text-muted-foreground">Create a workspace to start writing specs, standards and research.</p>
        <Button className="mt-4" asChild><Link href="/onboarding">Get started <ArrowRight className="h-4 w-4" /></Link></Button>
      </div>
    );
  }

  // The explainer only helps while the workspace is still empty-ish (per the design: show when
  // there are no documents, or no repositories at all). Once both exist, the overview stands alone.
  const showHowItWorks = !loading && (repoList.length === 0 || docs.length === 0);

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="mb-8 flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          {loading ? <Skeleton className="h-7 w-40" /> : <h1 className="t-display truncate">{wsName}</h1>}
          <p className="mt-0.5 text-muted-foreground">Your workspace at a glance — repositories and recent documents.</p>
        </div>
        <Button variant="outline" className="shrink-0 gap-1.5" asChild>
          <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
        </Button>
      </div>

      <div className={showHowItWorks ? 'grid gap-8 lg:grid-cols-[300px_1fr]' : ''}>
        {showHowItWorks && (
          <aside className="lg:sticky lg:top-6 lg:self-start">
            <HowItWorksFlow />
          </aside>
        )}

        <div className="min-w-0 space-y-10">
          {/* ── Repositories ─────────────────────────────────────────── */}
          <section>
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FolderGit2 className="h-4 w-4 text-muted-foreground" />
                <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Repositories</h2>
              </div>
              {!loading && repoList.length > 0 && (
                <Link href="/repositories" className="text-xs font-medium text-primary hover:underline">View all</Link>
              )}
            </div>
            {loading ? (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-24" />)}
              </div>
            ) : repoList.length === 0 ? (
              <Card className="flex flex-col items-start gap-1 p-5">
                <p className="text-sm font-medium">No repositories yet</p>
                <p className="text-sm text-muted-foreground">
                  Create one, or connect GitHub, to track issues, boards, releases and specs.
                </p>
                <Button size="sm" className="mt-3 gap-1.5" onClick={openNewProject}>
                  <Plus className="h-4 w-4" /> New project
                </Button>
              </Card>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {repoList.slice(0, 6).map((r) => (
                  <Link
                    key={r.id}
                    href={`/${r.owner!.username}/${r.name}`}
                    className="group flex flex-col gap-2 rounded-xl border border-border bg-card p-4 transition-colors hover:border-primary/40 hover:bg-muted/30"
                  >
                    <div className="flex items-center gap-2.5">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-[11px] font-bold text-primary">
                        {initials(r.name)}
                      </span>
                      <span className="min-w-0 flex-1 truncate text-sm font-semibold">{r.name}</span>
                      <ArrowRight className="h-4 w-4 -translate-x-1 text-muted-foreground opacity-0 transition-all group-hover:translate-x-0 group-hover:opacity-100" />
                    </div>
                    {r.description && <p className="line-clamp-2 text-xs text-muted-foreground">{r.description}</p>}
                    {r.updated_at && <p className="mt-auto text-[11px] text-muted-foreground" title={relativeTime(r.updated_at).abs}>Updated {relativeTime(r.updated_at).rel}</p>}
                  </Link>
                ))}
              </div>
            )}
          </section>

          {/* ── Recent documents ─────────────────────────────────────── */}
          <section>
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <FileText className="h-4 w-4 text-muted-foreground" />
                <h2 className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Recent documents</h2>
              </div>
              {!loading && docs.length > 0 && (
                <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'} className="text-xs font-medium text-primary hover:underline">
                  View all
                </Link>
              )}
            </div>
            {loading ? (
              <div className="space-y-2">
                {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-12" />)}
              </div>
            ) : docs.length === 0 ? (
              <Card className="flex flex-col items-start gap-1 p-5">
                <p className="text-sm font-medium">No documents yet</p>
                <p className="text-sm text-muted-foreground">
                  Write specs, standards and research in Documents — each with its own AI assistant.
                </p>
                <Button size="sm" className="mt-3 gap-1.5" asChild>
                  <Link href={slug ? `/workspaces/${slug}/docs` : '/documents'}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
                </Button>
              </Card>
            ) : (
              <Card className="divide-y divide-border overflow-hidden p-0">
                {docs.map((d) => {
                  const sp = statusPill(d.status);
                  return (
                    <Link
                      key={d.id}
                      href={`/workspaces/${slug}/docs/${d.id}`}
                      className="flex items-center gap-3 px-4 py-3 transition-colors hover:bg-muted/40"
                    >
                      <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">{d.title || 'Untitled'}</span>
                      <span className={`pill ${sp.badge} shrink-0`}>{sp.label}</span>
                      <span className="hidden w-20 shrink-0 text-right text-[11px] text-muted-foreground md:block" title={relativeTime(d.updated_at).abs}>{relativeTime(d.updated_at).rel}</span>
                    </Link>
                  );
                })}
              </Card>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
