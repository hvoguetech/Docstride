'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Building2, ArrowRight, Loader2, AlertTriangle } from 'lucide-react';

interface Workspace {
  id: string;
  name: string;
  slug: string;
  description: string | null;
}

interface WorkspaceListResponse {
  workspaces: Workspace[];
  total: number;
}

export default function WorkspacesIndexPage() {
  const router = useRouter();
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        // The backend scopes this to workspaces owned by the current user, so a user
        // only ever sees their own — never another tenant's (e.g. the demo "Acme").
        const res = await apiFetch<WorkspaceListResponse>('/workspaces');
        const list = res.workspaces || [];
        if (cancelled) return;
        // One tenant = one workspace in the common case — go straight to it.
        if (list.length === 1) {
          router.replace(`/workspaces/${list[0].slug}`);
          return;
        }
        setWorkspaces(list);
      } catch (err: any) {
        if (!cancelled) setError(err.message || 'Failed to load workspaces');
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [router]);

  return (
    <div className="container mx-auto px-4 py-8 space-y-6">
      <div className="flex items-center gap-3">
        <Building2 className="h-7 w-7 text-primary" />
        <h1 className="t-display">Workspaces</h1>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Loading: null = still fetching (or redirecting to the single workspace). */}
      {!error && workspaces === null && (
        <div className="flex items-center justify-center py-16">
          <Loader2 className="h-8 w-8 animate-spin text-muted-foreground" />
        </div>
      )}

      {!error && workspaces !== null && workspaces.length === 0 && (
        <div className="border rounded-lg p-12 text-center">
          <Building2 className="h-10 w-10 mx-auto mb-3 text-muted-foreground/40" />
          <p className="font-medium">No workspaces yet</p>
          <p className="text-sm text-muted-foreground mt-1">
            You don&apos;t belong to any workspace. One is created automatically when you sign in
            with your organization&apos;s Google account.
          </p>
        </div>
      )}

      {!error && workspaces !== null && workspaces.length > 0 && (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {workspaces.map((ws) => (
            <Link key={ws.id} href={`/workspaces/${ws.slug}`} className="block">
              <Card className="h-full transition-colors hover:border-primary/50 hover:bg-accent/40">
                <CardHeader>
                  <div className="flex items-center justify-between">
                    <CardTitle className="flex items-center gap-2 text-lg">
                      <Building2 className="h-5 w-5 text-primary" />
                      {ws.name}
                    </CardTitle>
                    <ArrowRight className="h-4 w-4 text-muted-foreground" />
                  </div>
                  {ws.description && <CardDescription>{ws.description}</CardDescription>}
                </CardHeader>
                <CardContent>
                  <span className="text-xs text-muted-foreground">/{ws.slug}</span>
                </CardContent>
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
