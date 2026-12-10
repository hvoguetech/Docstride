/**
 * Status icons, Linear-style: one family of circles that fill up as the work moves on.
 *
 *   To do        empty ring          In progress  half-filled        In review (and similar) three-quarters
 *   Waiting      ring with a pause   Blocked      solid red "no entry"
 *   Dev done     ring with a tick    Closed       solid tick
 *
 * A repository's custom statuses get a ring with a dot in their own colour. Colours follow the theme via
 * Tailwind text classes (the shapes draw in ``currentColor``).
 */
import { cn } from '@/lib/utils';

const TONE: Record<string, string> = {
  open: 'text-zinc-400 dark:text-zinc-500',
  in_progress: 'text-yellow-500',
  waiting: 'text-amber-600 dark:text-amber-500',
  blocked: 'text-red-600 dark:text-red-500',
  dev_done: 'text-indigo-500 dark:text-indigo-400',
  closed: 'text-indigo-500 dark:text-indigo-400',
};

/** Custom statuses: their palette colour (see STATUS_COLORS). */
const COLOR_TONE: Record<string, string> = {
  grey: 'text-zinc-400 dark:text-zinc-500', blue: 'text-blue-500', amber: 'text-amber-500', red: 'text-red-500',
  purple: 'text-violet-500', green: 'text-emerald-500', teal: 'text-teal-500', pink: 'text-pink-500',
  orange: 'text-orange-500',
};

export function StatusGlyph({
  statusKey, color, predefined = true, className = 'h-4 w-4',
}: { statusKey: string; color?: string | null; predefined?: boolean; className?: string }) {
  const known = predefined && statusKey in TONE;
  const tone = known ? TONE[statusKey] : COLOR_TONE[color || 'grey'] ?? COLOR_TONE.grey;
  const ring = <circle cx="10" cy="10" r="7.5" fill="none" stroke="currentColor" strokeWidth="1.8" />;
  let inner: React.ReactNode = null;
  if (!known) {
    // A custom status that names review gets the "almost there" fill; others a dot.
    inner = /review|qa/i.test(statusKey)
      ? <path d="M10 10 L10 4.5 A5.5 5.5 0 1 1 4.5 10 Z" fill="currentColor" />
      : <circle cx="10" cy="10" r="3.2" fill="currentColor" />;
  } else if (statusKey === 'in_progress') {
    inner = <path d="M10 10 L10 4.5 A5.5 5.5 0 0 1 10 15.5 Z" fill="currentColor" />;
  } else if (statusKey === 'waiting') {
    inner = <><rect x="7.4" y="6.5" width="1.9" height="7" rx="0.8" fill="currentColor" /><rect x="10.7" y="6.5" width="1.9" height="7" rx="0.8" fill="currentColor" /></>;
  } else if (statusKey === 'dev_done') {
    inner = <path d="M6.8 10.2l2.2 2.2 4.2-4.4" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" />;
  }
  const solid = known && (statusKey === 'blocked' || statusKey === 'closed');
  return (
    <svg viewBox="0 0 20 20" aria-hidden className={cn('shrink-0', tone, className)}>
      {solid ? (
        <>
          <circle cx="10" cy="10" r="8.5" fill="currentColor" />
          {statusKey === 'blocked'
            ? <path d="M6 10h8" stroke="white" strokeWidth="2" strokeLinecap="round" />
            : <path d="M6.6 10.2l2.3 2.3 4.5-4.6" fill="none" stroke="white" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />}
        </>
      ) : (
        <>{ring}{inner}</>
      )}
    </svg>
  );
}

/** Priority as Linear's signal bars (an orange "!" square for urgent). */
export function PriorityBars({ priority, className = 'h-4 w-4' }: { priority?: string | null; className?: string }) {
  const label = { critical: 'Urgent', high: 'High', normal: 'Normal', medium: 'Normal', low: 'Low' }[priority || ''] ?? 'No priority';
  if (priority === 'critical') {
    return (
      <span role="img" aria-label={`Priority: ${label}`} title={`Priority: ${label}`}
        className={cn('grid shrink-0 place-items-center rounded-[4px] bg-orange-500 text-[10.5px] font-extrabold leading-none text-white', className)}>!</span>
    );
  }
  const n = { high: 3, normal: 2, medium: 2, low: 1 }[priority || ''] ?? 0;
  return (
    <svg role="img" aria-label={`Priority: ${label}`} viewBox="0 0 16 16" className={cn('shrink-0', className)}>
      <title>{`Priority: ${label}`}</title>
      {[0, 1, 2].map((i) => (
        <rect key={i} x={1.5 + i * 4.8} y={11 - i * 3.5} width="3.4" height={3.5 + i * 3.5} rx="1"
          className={i < n ? 'fill-foreground/70' : 'fill-foreground/15'} />
      ))}
    </svg>
  );
}
