'use client';

/**
 * ReplayPlayer (nhi.10) — client-side step-through of a run's ordered timeline.
 *
 * Pure UI over events already loaded on the detail page (no backend). A cursor
 * walks the seq-ordered events; the parent uses {@link cursorEventId} to ring the
 * current step and {@link revealedEventIds} to reveal events up to the cursor and
 * mute the rest. Play advances on an interval; the controls are prev/next/play.
 */

import { useEffect } from 'react';
import { Button } from '@/components/ui/button';
import {
  Play,
  Pause,
  SkipBack,
  SkipForward,
  ChevronFirst,
  ChevronLast,
} from 'lucide-react';

export interface ReplayState {
  /** Index into the ordered events array; -1 means "not started" (show all). */
  cursor: number;
  playing: boolean;
}

const PLAY_INTERVAL_MS = 900;

export function ReplayPlayer({
  total,
  state,
  setState,
  currentLabel,
}: {
  total: number;
  state: ReplayState;
  setState: React.Dispatch<React.SetStateAction<ReplayState>>;
  /** Short description of the step under the cursor, shown in the readout. */
  currentLabel?: string | null;
}) {
  const { cursor, playing } = state;
  const atStart = cursor <= 0;
  const atEnd = cursor >= total - 1;

  const goto = (next: number) =>
    setState((s) => ({ ...s, cursor: Math.max(0, Math.min(total - 1, next)) }));

  // Auto-advance while playing; stop at the end.
  useEffect(() => {
    if (!playing) return;
    if (atEnd) {
      setState((s) => ({ ...s, playing: false }));
      return;
    }
    const id = setTimeout(() => {
      setState((s) => ({
        ...s,
        cursor: Math.min(total - 1, s.cursor + 1),
      }));
    }, PLAY_INTERVAL_MS);
    return () => clearTimeout(id);
  }, [playing, cursor, atEnd, total, setState]);

  const togglePlay = () =>
    setState((s) => {
      // Pressing play at the very end restarts from the top.
      if (!s.playing && s.cursor >= total - 1) {
        return { cursor: 0, playing: true };
      }
      return { ...s, playing: !s.playing };
    });

  const exit = () => setState({ cursor: -1, playing: false });

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/30 px-3 py-2">
      <div className="flex items-center gap-1">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          onClick={() => goto(0)}
          disabled={atStart}
          title="First step"
        >
          <ChevronFirst className="h-4 w-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          onClick={() => goto(cursor - 1)}
          disabled={atStart}
          title="Previous step"
        >
          <SkipBack className="h-4 w-4" />
        </Button>
        <Button
          type="button"
          variant="secondary"
          size="icon"
          className="h-7 w-7"
          onClick={togglePlay}
          title={playing ? 'Pause' : 'Play'}
        >
          {playing ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          onClick={() => goto(cursor + 1)}
          disabled={atEnd}
          title="Next step"
        >
          <SkipForward className="h-4 w-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-7 w-7"
          onClick={() => goto(total - 1)}
          disabled={atEnd}
          title="Last step"
        >
          <ChevronLast className="h-4 w-4" />
        </Button>
      </div>

      <div className="flex min-w-0 flex-1 items-center gap-2">
        <span className="shrink-0 font-mono text-xs tabular-nums text-muted-foreground">
          {Math.max(0, cursor) + 1} / {total}
        </span>
        {currentLabel && (
          <span className="min-w-0 flex-1 truncate text-xs text-foreground">
            {currentLabel}
          </span>
        )}
      </div>

      <Button
        type="button"
        variant="ghost"
        size="sm"
        className="h-7 px-2 text-[11px]"
        onClick={exit}
      >
        Exit replay
      </Button>
    </div>
  );
}

export { PLAY_INTERVAL_MS };
