'use client';

/** Migrations list + the Connect front door: paste a Lovable repo → create a migration and
 *  launch Detect, then jump into the stage console. */
import { useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { queryKeys } from '@/lib/query-keys';
import { Rocket, Loader2 } from 'lucide-react';
import { migrationApi, StatusPill, type Migration } from './_shared';

/** Client-side sanity check so obvious non-GitHub input (e.g. lovable.dev) is caught before submit;
 *  the engine validates authoritatively. Accepts `owner/repo` or a github.com URL. */
function looksLikeGithubRepo(s: string): boolean {
  const t = s.trim().replace(/^https?:\/\//i, '').replace(/^git@github\.com:/i, '').replace(/\.git$/i, '');
  if (/^github\.com\/[^/]+\/[^/]+/i.test(t)) return true;
  return /^[A-Za-z0-9][A-Za-z0-9-]*\/[A-Za-z0-9._-]+$/.test(t);
}

export default function MigrationsListPage() {
  const { owner, repo } = useParams<{ owner: string; repo: string }>();
  const router = useRouter();
  const qc = useQueryClient();
  const [sourceRepo, setSourceRepo] = useState('');

  const list = useQuery({
    queryKey: queryKeys.migrations.list(owner, repo),
    queryFn: () => migrationApi.list(owner, repo),
  });

  const create = useMutation({
    mutationFn: () => migrationApi.create(owner, repo, sourceRepo.trim()),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: queryKeys.migrations.all(owner, repo) });
      router.push(`/${owner}/${repo}/migrate/${res.migration.id}`);
    },
  });

  const trimmed = sourceRepo.trim();
  const invalidInput = trimmed.length > 0 && !looksLikeGithubRepo(trimmed);
  const migrations = list.data?.migrations ?? [];

  return (
    <div className="container mx-auto px-4 py-4">
      <div className="mb-4">
        <h1 className="flex items-center gap-2 text-2xl font-semibold">
          <Rocket className="h-6 w-6" /> Migrate
        </h1>
        <p className="text-sm text-muted-foreground">
          Move a Lovable app off Lovable onto Vercel + your own Supabase.
        </p>
      </div>

      <Card className="mb-6">
        <CardHeader>
          <CardTitle className="text-base">New migration</CardTitle>
          <CardDescription>
            Paste your app&apos;s <strong>GitHub repository</strong> — not the Lovable website.
            Use <code>owner/repo</code> or <code>https://github.com/owner/repo</code>.
            Don&apos;t know it? In Lovable → open your project → <strong>Settings → GitHub</strong>.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={(e) => { e.preventDefault(); if (trimmed && looksLikeGithubRepo(trimmed)) create.mutate(); }}
            className="flex gap-2"
          >
            <Input
              placeholder="your-org/your-app  or  https://github.com/your-org/your-app"
              value={sourceRepo}
              onChange={(e) => setSourceRepo(e.target.value)}
              className="flex-1"
            />
            <Button type="submit" disabled={!trimmed || invalidInput || create.isPending}>
              {create.isPending ? (<><Loader2 className="mr-2 h-4 w-4 animate-spin" />Analyzing…</>) : 'Analyze'}
            </Button>
          </form>
          {invalidInput && (
            <p className="mt-2 text-xs text-amber-600">
              That doesn&apos;t look like a GitHub repo. Expected <code>owner/repo</code> or a github.com URL.
            </p>
          )}
          {create.isError && (
            <p className="mt-2 text-xs text-red-600">{(create.error as Error).message}</p>
          )}
        </CardContent>
      </Card>

      <div className="rounded-xl border border-border overflow-hidden">
        <div className="bg-muted px-4 py-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
          Migrations
        </div>
        {list.isLoading && <div className="p-4 text-sm text-muted-foreground">Loading…</div>}
        {!list.isLoading && migrations.length === 0 && (
          <div className="p-4 text-sm text-muted-foreground">No migrations yet.</div>
        )}
        <ul className="divide-y divide-border">
          {migrations.map((m: Migration) => (
            <li key={m.id}>
              <Link
                href={`/${owner}/${repo}/migrate/${m.id}`}
                className="flex items-center justify-between px-4 py-3 transition-colors hover:bg-muted/60"
              >
                <div className="min-w-0">
                  <div className="truncate text-sm font-medium">{m.source_repo}</div>
                  <div className="text-xs text-muted-foreground">
                    stage: {m.current_stage}
                    {m.detected?.archetype ? ` · ${m.detected.archetype}` : ''}
                    {m.detected?.backend ? ` · ${m.detected.backend}` : ''}
                  </div>
                </div>
                <StatusPill status={m.status} />
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
