import type { ReactNode } from 'react';

/**
 * Main column for full-width pages that sit next to a sidebar (Specs, a project in Documents):
 * 16px sides, 24px top, centred up to the container width. It's also a size container, so
 * full-bleed views (the doc editor) can span exactly this column with 100cqw.
 */
export function PageFrame({ children }: { children: ReactNode }) {
  return (
    <main className="min-w-0 flex-1 [container-type:inline-size]">
      <div className="container mx-auto px-4 py-6">{children}</div>
    </main>
  );
}
