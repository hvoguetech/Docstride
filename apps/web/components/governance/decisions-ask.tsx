'use client';

/**
 * DecisionsAsk — a natural-language search over the project's decisions (atlas). Posts to /kb/ask,
 * which has an LLM write a safe read-only SELECT over the tenant-scoped kb.* views (including
 * kb.decisions, now spec-linked) and summarizes the rows. So "what did we decide about payment
 * methods for checkout?" spans every spec and cites the source — no per-spec hunting.
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Loader2, Sparkles, ChevronDown } from 'lucide-react';

type AskResult = {
  answer?: string;
  sql?: string;
  columns?: string[];
  rows?: unknown[][];
  row_count?: number;
  error?: string;
};

export function DecisionsAsk({ owner, repo }: { owner: string; repo: string }) {
  const [q, setQ] = useState('');
  const [asking, setAsking] = useState(false);
  const [res, setRes] = useState<AskResult | null>(null);
  const [showQuery, setShowQuery] = useState(false);

  const ask = async () => {
    const question = q.trim();
    if (!question || asking) return;
    setAsking(true);
    setRes(null);
    setShowQuery(false);
    try {
      const r = await apiFetch<AskResult>(`/repos/${owner}/${repo}/kb/ask`,
        { method: 'POST', body: JSON.stringify({ question }) });
      setRes(r);
    } catch (e) {
      setRes({ error: e instanceof Error ? e.message : 'Ask failed' });
    } finally {
      setAsking(false);
    }
  };

  return (
    <Card>
      <CardContent className="space-y-3 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 shrink-0 text-muted-foreground" />
          <Input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') ask(); }}
            placeholder="Ask across every spec — e.g. “what did we decide about payment methods for checkout?”"
            className="h-9"
            disabled={asking}
          />
          <Button onClick={ask} disabled={asking || !q.trim()} className="gap-1.5">
            {asking ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Ask
          </Button>
        </div>

        {res && (
          <div className="rounded-md border bg-muted/30 p-3">
            <p className={`whitespace-pre-wrap text-sm ${res.answer ? '' : 'text-destructive'}`}>
              {res.answer || res.error || 'No answer.'}
            </p>
            {res.sql && (
              <div className="mt-2">
                <button type="button" onClick={() => setShowQuery((s) => !s)}
                  className="inline-flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground">
                  <ChevronDown className={`h-3 w-3 transition ${showQuery ? 'rotate-180' : ''}`} />
                  query &amp; rows{typeof res.row_count === 'number' ? ` (${res.row_count})` : ''}
                </button>
                {showQuery && (
                  <div className="mt-1 space-y-2">
                    <pre className="overflow-auto rounded bg-background p-2 text-[11px]">{res.sql}</pre>
                    {res.columns && res.rows && res.rows.length > 0 && (
                      <div className="max-h-64 overflow-auto rounded border">
                        <table className="w-full text-[11px]">
                          <thead>
                            <tr className="border-b bg-muted text-[10px] uppercase tracking-wide text-muted-foreground">
                              {res.columns.map((c) => <th key={c} className="px-2 py-1 text-left font-medium">{c}</th>)}
                            </tr>
                          </thead>
                          <tbody>
                            {res.rows.slice(0, 25).map((row, i) => (
                              <tr key={i} className="border-b last:border-0">
                                {row.map((cell, j) => (
                                  <td key={j} className="px-2 py-1">{cell === null || cell === undefined ? '—' : String(cell)}</td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
