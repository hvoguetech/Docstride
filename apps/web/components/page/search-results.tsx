import type { ReactNode } from 'react';
import { Card } from '@/components/ui/card';

export interface SearchResult {
  id: string;
  icon: ReactNode;
  title: string;
  subtitle?: string;
  meta?: string;
  onSelect: () => void;
}

/**
 * Results card shown in place of the overview while a search is typed:
 * "3 specs match “api”  [Clear]" and one row per result (icon, title, folder, when).
 */
export function SearchResults({
  query,
  results,
  noun,
  onClear,
}: {
  query: string;
  results: SearchResult[];
  /** Singular / plural of what is searched, e.g. ['spec', 'specs']. */
  noun: [string, string];
  onClear: () => void;
}) {
  const [one, many] = noun;
  return (
    <Card>
      <div className="flex items-center justify-between gap-3 border-b px-4 py-2.5 text-sm">
        <span className="font-medium">
          {results.length} {results.length === 1 ? `${one} matches` : `${many} match`} “{query.trim()}”
        </span>
        <button type="button" onClick={onClear} className="text-muted-foreground hover:text-foreground">
          Clear
        </button>
      </div>
      {results.length === 0 ? (
        <p className="px-4 py-10 text-center text-sm text-muted-foreground">No {many} match your search.</p>
      ) : (
        <ul className="divide-y">
          {results.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={r.onSelect}
                className="flex w-full items-center gap-3 px-4 py-2.5 text-left transition-colors hover:bg-muted/50"
              >
                {r.icon}
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{r.title}</span>
                  {r.subtitle && <span className="block truncate text-xs text-muted-foreground">{r.subtitle}</span>}
                </span>
                {r.meta && <span className="shrink-0 text-xs text-muted-foreground">{r.meta}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
