import type { ReactNode } from 'react';
import { Card, CardContent } from '@/components/ui/card';
import { cn } from '@/lib/utils';

/**
 * Explorer on the left, content on the right — the Specs / Documents body under a PageTabs bar.
 *   • Nothing open: the Explorer card hangs from the tab bar's rule, the content keeps a 24px gap.
 *   • An item open (`open`): Explorer and item form ONE surface (no gap, shared divider); the
 *     Explorer can be hidden (`explorerHidden`) for more room. Put the item in a <DetailPane>.
 */
export function ExplorerLayout({
  explorer,
  open,
  explorerHidden = false,
  children,
}: {
  explorer: ReactNode;
  open: boolean;
  explorerHidden?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={cn('flex', open ? 'gap-0' : 'gap-6')}>
      {/* Explorer: no top border / top corners — its top edge is the tab bar's rule */}
      <aside className={cn('w-64 shrink-0', open && explorerHidden && 'hidden')}>
        <Card className={cn('rounded-t-none border-t-0', open && 'rounded-br-none border-r-0')}>
          <CardContent className="p-3">{explorer}</CardContent>
        </Card>
      </aside>
      <div className={cn('min-w-0 flex-1', open ? 'pt-0' : 'pt-6')}>{children}</div>
    </div>
  );
}

/**
 * The open item beside the Explorer: a bordered flex row filling the window below the tab bar,
 * joined to the Explorer (square bottom-left corner while the Explorer shows).
 */
export function DetailPane({ explorerHidden = false, children }: { explorerHidden?: boolean; children: ReactNode }) {
  return (
    <div
      className={cn(
        'flex h-[calc(100vh-12.5rem)] min-h-[560px] overflow-hidden rounded-b-lg border border-t-0 bg-background',
        !explorerHidden && 'rounded-bl-none',
      )}
    >
      {children}
    </div>
  );
}
