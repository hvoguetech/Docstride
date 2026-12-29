'use client';

/**
 * /issue/DP-9 — an issue's address by its ID alone.
 *
 * Normally this page never renders: the middleware looks the ID up and serves the issue page in its place
 * (keeping /issue/DP-9 in the address bar). It renders only when that lookup found nothing — the ID doesn't
 * exist, you can't open it, or the API was unreachable —
 * and says which, so the person isn't left on a blank page.
 */
import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { useParams } from 'next/navigation';
import { CircleDot, Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';


export default function IssueByKeyPage() {
  const { key: raw } = useParams<{ key: string }>();
  const key = decodeURIComponent(raw || '').toUpperCase();
  const [state, setState] = useState<'loading' | 'missing' | 'error'>('loading');

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ owner?: string }>(`/issue-keys/${encodeURIComponent(key)}`)
      .then((hit) => {
        if (cancelled) return;
        // Found now (e.g. the lookup failed a moment ago): open it the normal way.
        if (hit?.owner) window.location.replace(`/issue/${key}`);
        else setState('missing');
      })
      .catch((e: any) => {
        if (cancelled) return;
        setState(e?.status === 404 || e?.status === 409 ? 'missing' : 'error');
      });
    return () => { cancelled = true; };
  }, [key]);

  return (
    <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
      <CircleDot aria-hidden className="h-8 w-8 text-muted-foreground" />
      {state === 'loading' && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" />Opening {key}…</p>
      )}
      {state === 'missing' && (
        <>
          <h1 className="text-[17px] font-semibold">{key} isn&apos;t available</h1>
          <p className="max-w-sm text-sm text-muted-foreground">
            There&apos;s no issue with this ID, or it&apos;s in a project you can&apos;t open.
          </p>
          <Link href="/repositories" className="text-sm font-medium text-primary hover:underline">Go to your projects</Link>
        </>
      )}
      {state === 'error' && (
        <>
          <h1 className="text-[17px] font-semibold">Couldn&apos;t open {key}</h1>
          <p className="text-sm text-muted-foreground">The server didn&apos;t answer. Try again in a moment.</p>
          <button type="button" onClick={() => window.location.reload()} className="text-sm font-medium text-primary hover:underline">Try again</button>
        </>
      )}
    </div>
  );
}
