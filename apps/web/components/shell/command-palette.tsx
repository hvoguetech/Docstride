'use client';

/**
 * CommandPalette — the ⌘K search/jump overlay from the rail and side-panel search boxes.
 * A functional shell: filter + jump to the primary surfaces. Full cross-workspace search
 * results are wired in a later pass (there's components/builder/workspace-search-dialog.tsx
 * to fold in). Opened/closed by AppShell, which owns the global ⌘K listener.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Search, Sparkles, FileText, Inbox as InboxIcon, Settings, CornerDownLeft, FolderGit2 } from 'lucide-react';
import { cn } from '@/lib/utils';

interface Cmd { label: string; hint: string; href: string; Icon: typeof Search }

// Primary workspace-level surfaces. Products aren't listed here — the app is "in" one product at a
// time via the rail switcher, and there's no products listing page to jump to anymore.
const COMMANDS: Cmd[] = [
  { label: 'Documents', hint: 'Open the library', href: '/documents', Icon: FileText },
  { label: 'Inbox', hint: 'Mentions & reviews', href: '/inbox', Icon: InboxIcon },
  { label: 'Repositories', hint: 'Issues, boards & releases', href: '/repositories', Icon: FolderGit2 },
  { label: 'Settings', hint: 'Preferences & workspace', href: '/settings', Icon: Settings },
];

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (v: boolean) => void }) {
  const router = useRouter();
  const [q, setQ] = useState('');
  const [i, setI] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const results = useMemo(() => {
    const n = q.trim().toLowerCase();
    return n ? COMMANDS.filter((c) => c.label.toLowerCase().includes(n) || c.hint.toLowerCase().includes(n)) : COMMANDS;
  }, [q]);

  useEffect(() => { if (open) { setQ(''); setI(0); setTimeout(() => inputRef.current?.focus(), 0); } }, [open]);
  useEffect(() => { setI(0); }, [q]);

  if (!open) return null;

  const go = (href: string) => { onOpenChange(false); router.push(href); };

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { onOpenChange(false); }
    else if (e.key === 'ArrowDown') { e.preventDefault(); setI((v) => Math.min(v + 1, results.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setI((v) => Math.max(v - 1, 0)); }
    else if (e.key === 'Enter') { e.preventDefault(); if (results[i]) go(results[i].href); }
  };

  return (
    <div className="fixed inset-0 z-[100] flex items-start justify-center bg-black/30 p-4 pt-[14vh]" onClick={() => onOpenChange(false)}>
      <div
        className="w-full max-w-[560px] overflow-hidden rounded-2xl border border-border bg-popover text-popover-foreground shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-border px-4">
          <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            ref={inputRef}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={onKey}
            placeholder="Search everything…"
            className="h-12 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
          />
          <span className="kbd">Esc</span>
        </div>
        <div className="max-h-[52vh] overflow-y-auto p-1.5">
          {results.length === 0 ? (
            <p className="px-3 py-8 text-center text-sm text-muted-foreground">No matches.</p>
          ) : results.map((c, idx) => {
            const Icon = c.Icon;
            return (
              <button
                key={c.href}
                onMouseEnter={() => setI(idx)}
                onClick={() => go(c.href)}
                className={cn('flex w-full items-center gap-3 rounded-[10px] px-3 py-2.5 text-left', idx === i ? 'bg-accent' : '')}
              >
                <Icon className={cn('h-4 w-4 shrink-0', idx === i ? 'text-primary' : 'text-muted-foreground')} />
                <span className="flex-1">
                  <span className="block text-[13.5px] font-medium">{c.label}</span>
                  <span className="block text-[11.5px] text-muted-foreground">{c.hint}</span>
                </span>
                {idx === i && <CornerDownLeft className="h-3.5 w-3.5 text-muted-foreground" />}
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
