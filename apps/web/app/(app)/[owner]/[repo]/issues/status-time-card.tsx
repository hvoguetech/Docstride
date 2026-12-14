'use client';

/**
 * The status icon at the start of each row in the issues table. Hovering it shows "Time in status" — how long
 * the issue has spent in each status, in the order it first entered them — with "Change status" (S) at the
 * bottom. Clicking the icon (or pressing S while the card is open) lists the repository's statuses to move the
 * issue. Table view only.
 */

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Check, Loader2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import type { RepoStatus } from '@/lib/repo-statuses';

type Item = { status: string; seconds: number; current: boolean };

/** "13s", "4m", "4h", "2d", "6w" — the largest whole unit (days up to two weeks). */
export function shortDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  if (s < 14 * 86400) return `${Math.floor(s / 86400)}d`;
  return `${Math.floor(s / (7 * 86400))}w`;
}

// Loaded once per issue and status; a status change asks again.
const cache = new Map<string, Item[]>();

export function StatusTimeCard({
  owner, repo, number, statusKey, statuses, renderIcon, onChange,
}: {
  owner: string; repo: string; number: number; statusKey: string; statuses: RepoStatus[];
  renderIcon: (key: string, className?: string) => ReactNode;
  onChange: (key: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<'time' | 'pick'>('time');
  const cacheKey = `${owner}/${repo}#${number}:${statusKey}`;
  const [items, setItems] = useState<Item[] | null>(() => cache.get(cacheKey) ?? null);
  const [error, setError] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const label = (key: string) => statuses.find((s) => s.key === key)?.label ?? key.replace(/_/g, ' ');

  useEffect(() => {
    if (!open || mode !== 'time') return;
    const hit = cache.get(cacheKey);
    if (hit) { setItems(hit); return; }
    let live = true;
    setItems(null); setError(false);
    apiFetch<{ items: Item[] }>(`/repos/${owner}/${repo}/issues/${number}/time-in-status`)
      .then((r) => { if (!live) return; cache.set(cacheKey, r.items); setItems(r.items); })
      .catch(() => { if (live) setError(true); });
    return () => { live = false; };
  }, [open, mode, cacheKey, owner, repo, number]);

  // S switches to the status list while the card is open (as in Linear).
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === 's' && !e.metaKey && !e.ctrlKey && !e.altKey && mode === 'time') {
        e.preventDefault(); setMode('pick');
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, mode]);

  const show = () => { if (timer.current) clearTimeout(timer.current); timer.current = setTimeout(() => setOpen(true), 250); };
  const hide = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => { setOpen(false); setMode('time'); }, 150);
  };
  const keep = () => { if (timer.current) clearTimeout(timer.current); };

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (!o) setMode('time'); }}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={`Status: ${label(statusKey)}. Time in status`}
          onMouseEnter={show}
          onMouseLeave={hide}
          onClick={(e) => { e.preventDefault(); e.stopPropagation(); if (timer.current) clearTimeout(timer.current); setOpen(true); setMode('pick'); }}
          className="grid h-[22px] w-[22px] shrink-0 place-items-center rounded-md outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
        >
          {renderIcon(statusKey, 'h-[17px] w-[17px]')}
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start" side="bottom" sideOffset={6}
        className="w-[230px] p-0"
        onMouseEnter={keep} onMouseLeave={mode === 'time' ? hide : undefined}
        onOpenAutoFocus={(e) => e.preventDefault()}
        onClick={(e) => e.stopPropagation()}
      >
        {mode === 'time' ? (
          <div>
            <div className="px-3 pb-1.5 pt-2.5 text-[13px] font-semibold">Time in status</div>
            {error ? (
              <p className="px-3 pb-2.5 text-[12.5px] text-muted-foreground">Couldn&apos;t load the times.</p>
            ) : items === null ? (
              <div className="flex justify-center py-3"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
            ) : (
              <ul className="px-1.5 pb-1.5">
                {items.map((it) => (
                  <li key={it.status} className="flex items-center gap-2.5 rounded-md px-1.5 py-1.5 text-[13px]">
                    {renderIcon(it.status, 'h-4 w-4')}
                    <span className={cn('min-w-0 flex-1 truncate', it.current ? 'font-medium text-foreground' : 'text-foreground/75')}>{label(it.status)}</span>
                    <span className="shrink-0 tabular-nums text-muted-foreground">{shortDuration(it.seconds)}</span>
                  </li>
                ))}
              </ul>
            )}
            <button
              type="button"
              onClick={() => setMode('pick')}
              className="flex w-full items-center justify-between border-t border-border px-3 py-2 text-left text-[13px] outline-none hover:bg-muted focus-visible:bg-muted"
            >
              Change status
              <kbd className="rounded border border-border bg-muted/60 px-1.5 text-[11px] font-medium text-muted-foreground">S</kbd>
            </button>
          </div>
        ) : (
          <div role="listbox" aria-label="Change status" className="p-1">
            {statuses.filter((s) => !s.hidden || s.key === statusKey).map((s) => (
              <button
                key={s.key}
                type="button"
                role="option"
                aria-selected={s.key === statusKey}
                onClick={() => { setOpen(false); setMode('time'); if (s.key !== statusKey) onChange(s.key); }}
                className="flex w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left text-[13px] outline-none hover:bg-muted focus-visible:bg-muted"
              >
                {renderIcon(s.key, 'h-4 w-4')}
                <span className="flex-1 truncate">{s.label}</span>
                {s.key === statusKey && <Check className="h-3.5 w-3.5 text-primary" />}
              </button>
            ))}
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
