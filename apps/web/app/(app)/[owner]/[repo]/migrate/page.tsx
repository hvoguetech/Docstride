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
            Paste the Lovable app&apos;s GitHub repo (owner/name or URL). Detect classifies the app and
            checks whether we can reach its data.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={(e) => { e.preventDefault(); if (sourceRepo.trim()) create.mutate(); }}
            className="flex gap-2"
          >
            <Input
              placeholder="owner/name or https://github.com/owner/name"
              value={sourceRepo}
              onChange={(e) => setSourceRepo(e.target.value)}
              className="flex-1"
            />
            <Button type="submit" disabled={!sourceRepo.trim() || create.isPending}>
              {create.isPending ? (<><Loader2 className="mr-2 h-4 w-4 animate-spin" />Analyzing…</>) : 'Analyze'}
            </Button>
          </form>
          {create.isError && (
            <p className="mt-2 text-xs text-red-600">{(create.error as Error).message}</p>
          )}
        </CardContent>
      </Card>

      <div className="rounded-lg border">
        <div className="border-b px-4 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
          Migrations
        </div>
        {list.isLoading && <div className="p-4 text-sm text-muted-foreground">Loading…</div>}
        {!list.isLoading && migrations.length === 0 && (
          <div className="p-4 text-sm text-muted-foreground">No migrations yet.</div>
        )}
        <ul className="divide-y">
          {migrations.map((m: Migration) => (
            <li key={m.id}>
              <Link
                href={`/${owner}/${repo}/migrate/${m.id}`}
                className="flex items-center justify-between px-4 py-3 hover:bg-muted/50"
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
