'use client';

import { Star } from 'lucide-react';
import { toast } from 'sonner';
import { cn } from '@/lib/utils';

/** The star that adds or removes a favourite. Filled yellow when starred. */
export function FavoriteStar({
  active, onToggle, what, className, size = 'h-4 w-4',
}: { active: boolean; onToggle: () => Promise<unknown> | void; what: string; className?: string; size?: string }) {
  const label = active ? `Remove ${what} from favourites` : `Add ${what} to favourites`;
  return (
    <button
      type="button"
      aria-pressed={active}
      aria-label={label}
      title={active ? 'Remove from favourites' : 'Add to favourites'}
      onClick={(e) => {
        e.preventDefault(); e.stopPropagation();
        Promise.resolve(onToggle()).catch((err: any) => toast.error(err?.message || 'Could not update favourites'));
      }}
      className={cn('grid place-items-center rounded-md outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
        active ? 'text-amber-400' : 'text-muted-foreground hover:text-foreground', className)}
    >
      <Star aria-hidden className={cn(size, active && 'fill-amber-400')} />
    </button>
  );
}
