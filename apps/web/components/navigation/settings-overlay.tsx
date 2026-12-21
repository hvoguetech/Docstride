'use client';

/**
 * SettingsOverlay (atlas) — a full-height panel that overlaps the app rail when the gear is clicked.
 * Holds the secondary / admin navigation (Personal · Workspace · More) so the primary rail stays to
 * the few day-to-day surfaces. "Back to app" or the backdrop / Escape closes it. Search filters items.
 */

import { useEffect, useMemo, useState } from 'react';
import Link from '@/components/app-link';
import { usePathname } from 'next/navigation';
import { ArrowLeft, Search } from 'lucide-react';
import { cn } from '@/lib/utils';

export interface SettingsItem {
  title: string;
  href: string;
  icon: React.ComponentType<{ className?: string }>;
  external?: boolean;
  badge?: string;
}
export interface SettingsGroup { label: string; items: SettingsItem[] }

export function SettingsOverlay({ open, onClose, groups }: {
  open: boolean;
  onClose: () => void;
  groups: SettingsGroup[];
}) {
  const pathname = usePathname();
  const [q, setQ] = useState('');

  useEffect(() => {
    if (!open) { setQ(''); return; }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase();
    if (!needle) return groups;
    return groups
      .map((g) => ({ ...g, items: g.items.filter((i) => i.title.toLowerCase().includes(needle)) }))
      .filter((g) => g.items.length > 0);
  }, [groups, q]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex">
      {/* Panel — left-anchored, overlaps the rail. */}
      <div className="flex h-full w-72 shrink-0 flex-col border-r bg-background shadow-xl">
        <div className="flex items-center border-b px-3 py-2.5">
          <button onClick={onClose}
            className="flex items-center gap-1.5 text-sm font-medium text-muted-foreground transition-colors hover:text-foreground">
            <ArrowLeft className="h-4 w-4" /> Back to app
          </button>
        </div>
        <div className="border-b p-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
            <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search settings…"
              className="w-full rounded-md border bg-transparent py-1.5 pl-7 pr-2 text-sm outline-none focus:ring-1 focus:ring-ring" />
          </div>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto py-2">
          {filtered.length === 0 ? (
            <p className="px-3 py-6 text-center text-xs text-muted-foreground">No settings match &ldquo;{q}&rdquo;.</p>
          ) : filtered.map((g) => (
            <div key={g.label} className="mb-2">
              <div className="px-3 pb-1 pt-2 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground/70">
                {g.label}
              </div>
              {g.items.map((item) => {
                const Icon = item.icon;
                const active = pathname === item.href || (item.href !== '/' && pathname.startsWith(item.href));
                const cls = cn(
                  'mx-1 flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm transition-colors',
                  active ? 'bg-muted text-primary' : 'text-foreground hover:bg-muted',
                );
                const inner = (
                  <>
                    <Icon className={cn('h-4 w-4 shrink-0', active ? 'text-primary' : 'text-muted-foreground')} />
                    <span className="truncate">{item.title}</span>
                    {item.badge && (
                      <span className="ml-auto rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300">
                        {item.badge}
                      </span>
                    )}
                  </>
                );
                return item.external
                  ? <a key={item.href} href={item.href} className={cls} onClick={onClose}>{inner}</a>
                  : <Link key={item.href} href={item.href} className={cls} onClick={onClose}>{inner}</Link>;
              })}
            </div>
          ))}
        </div>
      </div>
      {/* Backdrop — click anywhere else to close. */}
      <div className="flex-1 bg-black/20" onClick={onClose} aria-hidden />
    </div>
  );
}
