'use client';

/**
 * Search dialog for the Documents explorer: type to find a spec, diagram, data model, mockup,
 * drawing or file in this project by name (or folder); ↑ / ↓ to move, Enter or click to open it
 * in a tab, Esc to close.
 */

import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Search, X } from 'lucide-react';
import { cn } from '@/lib/utils';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog';

export interface SearchEntry {
  id: string;
  name: string;
  icon: ReactNode;
  /** Folder path shown on the right ("docs / api"); empty for the root. */
  path?: string;
}

/** The name with the matched part in bold. */
function Highlight({ text, query }: { text: string; query: string }) {
  const i = query ? text.toLowerCase().indexOf(query) : -1;
  if (i < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, i)}
      <span className="font-semibold text-primary">{text.slice(i, i + query.length)}</span>
      {text.slice(i + query.length)}
    </>
  );
}

export function SearchDialog({
  open,
  onOpenChange,
  entries,
  onSelect,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  entries: SearchEntry[];
  onSelect: (id: string) => void;
}) {
  const [query, setQuery] = useState('');
  const [index, setIndex] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);

  // Start fresh each time it opens.
  useEffect(() => {
    if (open) { setQuery(''); setIndex(0); }
  }, [open]);

  const q = query.trim().toLowerCase();
  // Names that start with the query first, then names that contain it, then folder matches.
  const results = useMemo(() => {
    if (!q) return entries;
    return entries
      .flatMap((e) => {
        const at = e.name.toLowerCase().indexOf(q);
        if (at === 0) return [{ e, rank: 0 }];
        if (at > 0) return [{ e, rank: 1 }];
        if ((e.path || '').toLowerCase().includes(q)) return [{ e, rank: 2 }];
        return [];
      })
      .sort((a, b) => a.rank - b.rank)
      .map((r) => r.e);
  }, [entries, q]);

  useEffect(() => { setIndex(0); }, [q]);
  // Keep the highlighted row in view while moving with the keyboard.
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${index}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [index]);

  const choose = (id: string) => {
    onOpenChange(false);
    onSelect(id);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setIndex((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setIndex((i) => Math.max(i - 1, 0));
    } else if (e.key === 'Enter') {
      const hit = results[index];
      if (hit) { e.preventDefault(); choose(hit.id); }
    }
  };

  const activeOption = results[index] ? `documents-search-${results[index].id}` : undefined;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* Sits near the top (not centred) so it doesn't jump as the results change. */}
      <DialogContent className="top-[12vh] max-w-xl translate-y-0 gap-0 overflow-hidden p-0">
        <DialogTitle className="sr-only">Search files</DialogTitle>
        <DialogDescription className="sr-only">Find a spec, diagram or file in this project and open it.</DialogDescription>

        {/* The row shows focus (an accent underline) since the input itself has no outline. */}
        <div className="flex items-center gap-2 border-b px-4 focus-within:shadow-[inset_0_-2px_0_hsl(var(--ring))]">
          <Search aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
          <input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Search specs, diagrams and files…"
            aria-label="Search files"
            role="combobox"
            aria-expanded
            aria-controls="documents-search-results"
            aria-activedescendant={activeOption}
            autoComplete="off"
            className="h-12 min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              aria-label="Clear search"
              className="grid h-6 w-6 place-items-center rounded text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X aria-hidden className="h-3.5 w-3.5" />
            </button>
          )}
        </div>

        <div ref={listRef} id="documents-search-results" role="listbox" aria-label="Results" className="max-h-[50vh] overflow-y-auto p-2">
          {results.length === 0 ? (
            <p className="px-3 py-10 text-center text-sm text-muted-foreground">
              {entries.length === 0 ? 'No specs or files yet.' : <>No matches for “{query.trim()}”.</>}
            </p>
          ) : (
            results.map((r, i) => (
              <button
                key={r.id}
                id={`documents-search-${r.id}`}
                type="button"
                role="option"
                aria-selected={i === index}
                data-index={i}
                tabIndex={-1}
                onMouseMove={() => { if (i !== index) setIndex(i); }}
                onClick={() => choose(r.id)}
                className={cn(
                  'flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm',
                  i === index ? 'bg-accent text-foreground' : 'text-foreground',
                )}
              >
                {r.icon}
                <span className="min-w-0 flex-1 truncate"><Highlight text={r.name} query={q} /></span>
                {r.path && <span className={cn('max-w-[40%] shrink-0 truncate text-xs', i === index ? 'text-foreground/70' : 'text-muted-foreground')}>{r.path}</span>}
              </button>
            ))
          )}
        </div>

        <div className="flex items-center gap-3 border-t px-4 py-2 text-[11px] text-muted-foreground">
          <span aria-live="polite">{results.length} {results.length === 1 ? 'result' : 'results'}</span>
          <span className="ml-auto">↑ ↓ to move · Enter to open · Esc to close</span>
        </div>
      </DialogContent>
    </Dialog>
  );
}
