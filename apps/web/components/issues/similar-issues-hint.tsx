'use client';

// Inline "possible duplicates" hint for the issue create/edit form (atlas #204 P1).
// As the author types a title (+ body), debounce-calls POST /issues/similar and surfaces
// existing issues that look like duplicates BEFORE they file — catching dupes at the source.
// Fail-open: any error / no embeddings → renders nothing (never blocks issue creation).

import { useEffect, useState } from 'react';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { AlertTriangle } from 'lucide-react';
import { issueHref } from '@/lib/issue-key';

interface SimilarIssue {
  number: number;
  title: string;
  status: string;
  score: number;
}

export function SimilarIssuesHint({
  owner,
  repo,
  title,
  body,
}: {
  owner: string;
  repo: string;
  title: string;
  body?: string;
}) {
  const [matches, setMatches] = useState<SimilarIssue[]>([]);

  useEffect(() => {
    const q = (title || '').trim();
    if (q.length < 6) {
      setMatches([]);
      return; // wait for a meaningful title before querying
    }
    let cancelled = false;
    const timer = setTimeout(async () => {
      try {
        const res = await apiFetch<{ similar: SimilarIssue[] }>(
          `/repos/${owner}/${repo}/issues/similar`,
          {
            method: 'POST',
            body: JSON.stringify({ title: q, body: body || '', top_k: 5, min_score: 0.75 }),
          },
        );
        if (!cancelled) setMatches(res?.similar ?? []);
      } catch {
        if (!cancelled) setMatches([]); // fail-open (no embed key / disabled)
      }
    }, 500); // debounce typing
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [owner, repo, title, body]);

  if (matches.length === 0) return null;

  return (
    <div className="mt-2 rounded-md border border-amber-300 bg-amber-50 p-3 dark:border-amber-800 dark:bg-amber-950/30">
      <div className="flex items-center gap-1.5 text-sm font-medium text-amber-800 dark:text-amber-300">
        <AlertTriangle className="h-4 w-4" />
        Possible duplicates — check these before filing
      </div>
      <ul className="mt-2 space-y-1">
        {matches.map((m) => (
          <li key={m.number} className="text-sm">
            <Link
              href={issueHref(owner, repo, m.number, m.title)}
              target="_blank"
              className="text-primary hover:underline"
            >
              #{m.number} {m.title}
            </Link>
            <span className="ml-1.5 text-xs text-muted-foreground">
              ({m.status}
              {typeof m.score === 'number' ? ` · ${Math.round(m.score * 100)}% match` : ''})
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
