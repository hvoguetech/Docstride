'use client';

/**
 * AC attribution suggestions (atlas #361, #1) — make attribution a byproduct of evidence.
 *
 * When an acceptance criterion's evidence is a PR URL, LinkedPullRequest already knows which
 * issue that PR resolved. If that issue differs from the AC's current attribution, we propose
 * re-attributing it — so a release scopes to the issue that actually implemented the clause,
 * without anyone touching a dropdown. Proposals only; a human clicks Apply (accountability).
 * Self-hides when there's nothing to propose.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Sparkles, GitPullRequest, ArrowRight, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

interface Suggestion {
  ac_id: string;
  ac_ref: string | null;
  ac_description: string;
  section_title: string | null;
  current_issue_number: number | null;
  suggested_issue_number: number;
  suggested_issue_title: string;
  pr_number: number;
  source: 'pr_url' | 'pr_number';
}

export function AcAttributionPanel({
  owner, repo, docId, onApplied,
}: {
  owner: string; repo: string; docId: string; onApplied?: () => void;
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}/ac-attribution-suggestions`;
  const [items, setItems] = useState<Suggestion[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);  // 'all' | ac_id

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<{ suggestions: Suggestion[] }>(base);
      setItems(r.suggestions ?? []);
    } catch { setItems([]); } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const apply = async (acIds: string[] | null, key: string) => {
    setBusy(key);
    try {
      const r = await apiFetch<{ count: number }>(`${base}/apply`, {
        method: 'POST',
        body: JSON.stringify({ ac_ids: acIds }),
      });
      toast.success(`Attributed ${r.count} criterion${r.count === 1 ? '' : 'a'} from PR evidence.`);
      await load();
      onApplied?.();
    } catch {
      toast.error('Could not apply attribution.');
    } finally {
      setBusy(null);
    }
  };

  if (loading || items.length === 0) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Sparkles className="h-4 w-4 text-indigo-500" /> Attribution from evidence
            <span className="text-xs font-normal text-muted-foreground">
              {items.length} criteri{items.length === 1 ? 'on' : 'a'} point at a different issue
            </span>
          </CardTitle>
          <Button
            size="sm"
            className="h-7 gap-1 text-xs"
            disabled={busy !== null}
            onClick={() => apply(null, 'all')}
          >
            {busy === 'all' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            Apply all
          </Button>
        </div>
      </CardHeader>
      <CardContent className="pt-0">
        <ul className="space-y-1.5">
          {items.map((s) => (
            <li key={s.ac_id} className="flex items-center gap-2 text-sm">
              <span className="min-w-0 flex-1 truncate">
                {s.ac_ref && <span className="font-mono text-xs text-muted-foreground">{s.ac_ref} </span>}
                {s.ac_description}
              </span>
              <span className="flex shrink-0 items-center gap-1 text-xs text-muted-foreground">
                {s.current_issue_number != null ? `#${s.current_issue_number}` : 'unattributed'}
                <ArrowRight className="h-3 w-3" />
                <span className="font-medium text-foreground">#{s.suggested_issue_number}</span>
                <GitPullRequest className="ml-1 h-3 w-3" />
                <span>PR #{s.pr_number}</span>
              </span>
              <Button
                variant="outline"
                size="sm"
                className="h-6 shrink-0 px-2 text-[11px]"
                disabled={busy !== null}
                onClick={() => apply([s.ac_id], s.ac_id)}
              >
                {busy === s.ac_id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Apply'}
              </Button>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}
