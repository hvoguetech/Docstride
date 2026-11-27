'use client';

// Unified activity / decision feed (atlas #225) — governance decisions (issue activity
// log) + agent actions (tool calls), newest first. Reads GET /api/v1/activity/feed.

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Badge } from '@/components/ui/badge';
import { Loader2, AlertTriangle, Activity, User as UserIcon, Bot } from 'lucide-react';
import { RepoEmpty } from '@/components/shell/repo-page';
import { FleetPage, FleetSegmented } from '../fleet-page';

interface FeedItem {
  source: 'governance' | 'agent';
  kind: string;
  title: string;
  detail?: string | null;
  actor_name?: string | null;
  actor_type?: 'human' | 'agent' | null;
  issue_number?: number | null;
  run_id?: string | null;
  at?: string | null;
}
interface FeedResponse {
  window_days: number;
  items: FeedItem[];
}

const WINDOWS = [1, 7, 30];
const SOURCES = [
  { key: 'all', label: 'All' },
  { key: 'governance', label: 'Decisions' },
  { key: 'agent', label: 'Agent actions' },
] as const;

function timeAgo(at?: string | null): string {
  if (!at) return '';
  const t = Date.parse(at);
  if (Number.isNaN(t)) return '';
  const s = Math.max(0, Math.floor((Date.now() - t) / 1000));
  if (s < 60) return `${s}s ago`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  return `${Math.floor(h / 24)}d ago`;
}

export default function ActivityFeedPage() {
  const [days, setDays] = useState(7);
  const [source, setSource] = useState<'all' | 'governance' | 'agent'>('all');
  const [data, setData] = useState<FeedResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    apiFetch<FeedResponse>(`/activity/feed?days=${days}&source=${source}`)
      .then((d) => {
        if (!cancelled) setData(d);
      })
      .catch((e: any) => {
        if (!cancelled) setError(e?.message || 'Failed to load the activity feed.');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [days, source]);

  const items = data?.items ?? [];

  return (
    <FleetPage
      icon={Activity}
      title="Activity & decisions"
      description="Governance decisions and agent actions across your repos, newest first."
      actions={
        <FleetSegmented label="Time window" options={WINDOWS.map((w) => ({ value: w, label: `${w}d` }))} value={days} onChange={setDays} />
      }
      toolbar={
        <FleetSegmented
          label="Show"
          options={SOURCES.map((x) => ({ value: x.key, label: x.label }))}
          value={source}
          onChange={setSource}
        />
      }
    >
      {error && (
        <div role="alert" className="mb-3 flex items-center gap-2 rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {loading && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading activity…
        </div>
      )}

      {!loading && !error && items.length === 0 && (
        <RepoEmpty icon={Activity} title="No activity yet">
          Decisions and agent actions will appear here as work happens.
        </RepoEmpty>
      )}

      {!loading && !error && items.length > 0 && (
        <ul className="divide-y divide-border/70 overflow-hidden rounded-xl border border-border">
          {items.map((it, i) => (
            <li key={i} className="flex items-start gap-3 px-4 py-2.5 transition-colors hover:bg-muted/40">
              <div className="mt-0.5 shrink-0">
                {it.actor_type === 'agent' ? (
                  <Bot aria-hidden className="h-4 w-4 text-blue-500" />
                ) : (
                  <UserIcon aria-hidden className="h-4 w-4 text-muted-foreground" />
                )}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge
                    variant="outline"
                    className={
                      it.source === 'agent'
                        ? 'border-blue-400 text-[10px] text-blue-600 dark:text-blue-300'
                        : 'border-purple-400 text-[10px] text-purple-600 dark:text-purple-300'
                    }
                  >
                    {it.source === 'agent' ? 'Agent' : 'Decision'}
                  </Badge>
                  <span className="truncate text-[13px] font-medium">{it.title}</span>
                  {it.issue_number != null && <span className="text-xs text-muted-foreground">#{it.issue_number}</span>}
                </div>
                {it.detail && <p className="mt-0.5 line-clamp-2 text-[12.5px] text-muted-foreground">{it.detail}</p>}
                <div className="mt-1 flex items-center gap-2 text-[11.5px] text-muted-foreground/80">
                  <span>{it.actor_name || (it.actor_type === 'agent' ? 'agent' : 'unknown')}</span>
                  <span>·</span>
                  <span>{timeAgo(it.at)}</span>
                  {it.run_id && (
                    <>
                      <span>·</span>
                      <span className="font-mono">run {it.run_id.slice(0, 8)}</span>
                    </>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
    </FleetPage>
  );
}
