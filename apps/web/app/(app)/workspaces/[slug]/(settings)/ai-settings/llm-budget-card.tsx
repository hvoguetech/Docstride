'use client';

import { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Wallet, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

// Per-workspace LLM budget + spend (atlas #490 P3 / #493). Reads/sets the monthly USD cap enforced
// by this workspace's LiteLLM Proxy virtual key. Renders only when the spend proxy is enabled.

type Budget = {
  monthly_budget_usd: number | null;
  has_key: boolean;
  spend_usd: number | null;
  proxy_enabled: boolean;
};

export function LlmBudgetCard({ slug }: { slug: string }) {
  const qc = useQueryClient();
  const qkey = ['ws-llm-budget', slug] as const;
  const { data } = useQuery<Budget>({
    queryKey: qkey,
    queryFn: () => apiFetch<Budget>(`/workspaces/${slug}/llm-budget`),
  });
  const [cap, setCap] = useState('');
  useEffect(() => {
    if (data) setCap(data.monthly_budget_usd != null ? String(data.monthly_budget_usd) : '');
  }, [data]);

  const save = useMutation({
    mutationFn: (v: number | null) =>
      apiFetch(`/workspaces/${slug}/llm-budget`, { method: 'PUT', body: JSON.stringify({ monthly_budget_usd: v }) }),
    onSuccess: () => { toast.success('Budget saved'); qc.invalidateQueries({ queryKey: qkey }); },
    onError: (e: any) => toast.error(e.message || 'Save failed'),
  });

  if (!data || !data.proxy_enabled) return null; // only when the spend gateway is on

  const spend = data.spend_usd ?? 0;
  const budget = data.monthly_budget_usd;
  const pct = budget && budget > 0 ? Math.min(100, Math.round((spend / budget) * 100)) : null;

  return (
    <Card>
      <CardContent className="space-y-3 py-4">
        <div className="flex flex-wrap items-center gap-2">
          <Wallet className="h-4 w-4 text-muted-foreground" />
          <span className="font-medium">AI spend this month</span>
          <span className="ml-auto tabular-nums text-sm">
            ${spend.toFixed(4)}
            {budget != null
              ? <span className="text-muted-foreground"> / ${budget.toFixed(2)}</span>
              : <span className="text-muted-foreground"> · no cap</span>}
          </span>
        </div>

        {pct != null && (
          <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
            <div
              className={`h-full ${pct >= 100 ? 'bg-red-500' : pct >= 80 ? 'bg-amber-500' : 'bg-emerald-500'}`}
              style={{ width: `${pct}%` }}
            />
          </div>
        )}

        <div className="flex items-end gap-2">
          <div className="flex-1 space-y-1">
            <Label className="text-xs">Monthly budget (USD) — blank = unlimited</Label>
            <Input
              type="number" min="0" step="1" value={cap}
              onChange={(e) => setCap(e.target.value)}
              placeholder="e.g. 200"
            />
          </div>
          <Button disabled={save.isPending} onClick={() => save.mutate(cap.trim() === '' ? null : Number(cap))}>
            {save.isPending && <Loader2 className="mr-1 h-4 w-4 animate-spin" />} Save
          </Button>
        </div>

        <p className="text-xs text-muted-foreground">
          Metered across every AI feature in this workspace. When spend passes the cap, this workspace&apos;s
          AI calls are paused until the cap is raised or the month rolls over.
        </p>
      </CardContent>
    </Card>
  );
}
