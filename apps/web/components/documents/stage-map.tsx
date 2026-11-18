'use client';

/**
 * The "ⓘ" in the stage pill: hover (or focus) it for a map of how a document moves between stages and
 * when its text can be edited. The moves and the edit rule mirror the server (services/document_lifecycle.py
 * and canEditDocDirectly in document-view.tsx):
 *
 *   Draft → In Review → Approved → In Progress → Done;  In Review / In Progress → Needs Rework → Draft;
 *   Done → In Progress (reopen).  Text is editable in Draft, In Review and Needs Rework; Approved,
 *   In Progress and Done are locked.
 *
 * Stage names come from the workspace (the first stage of each phase), so a renamed stage reads right.
 */

import { Info } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { cn } from '@/lib/utils';

export type StageMapStage = { key: string; name: string; phase: string };

// phase → [fallback name, editable?]
const PHASES = {
  editing: ['Draft', true],
  review: ['In Review', true],
  approved: ['Approved', false],
  building: ['In Progress', false],
  done: ['Done', false],
  rework: ['Needs Rework', true],
} as const;
type Phase = keyof typeof PHASES;

// Box centres on a 680-wide canvas: the main row, then Needs Rework underneath In Review.
const POS: Record<Phase, { x: number; y: number }> = {
  editing: { x: 90, y: 48 }, review: { x: 214, y: 48 }, approved: { x: 338, y: 48 },
  building: { x: 462, y: 48 }, done: { x: 586, y: 48 }, rework: { x: 214, y: 198 },
};
const W = 100, H = 56;
const WIDTH: Partial<Record<Phase, number>> = { rework: 124 };   // "Needs Rework" is the longest name

export function StageMap({ stages, currentPhase }: { stages?: StageMapStage[]; currentPhase?: string }) {
  const nameOf = (p: Phase) => stages?.find((s) => s.phase === p)?.name ?? PHASES[p][0];
  return (
    <svg viewBox="0 0 680 300" role="img" aria-label="How a document moves between stages, and when it can be edited"
      className="h-auto w-[420px] max-w-full text-foreground">
      <defs>
        <marker id="stage-map-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M2 1L8 5L2 9" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
        </marker>
      </defs>
      {(Object.keys(PHASES) as Phase[]).map((p) => {
        const { x, y } = POS[p]; const w = WIDTH[p] ?? W; const editable = PHASES[p][1]; const here = p === currentPhase;
        return (
          <g key={p}>
            <rect x={x - w / 2} y={y - H / 2} width={w} height={H} rx={8}
              className={cn(editable ? 'fill-success/10 stroke-success' : 'fill-muted stroke-border')}
              strokeWidth={here ? 2.5 : 1} />
            <text x={x} y={y - 8} textAnchor="middle" dominantBaseline="central" className="fill-foreground text-[16px] font-semibold">{nameOf(p)}</text>
            <text x={x} y={y + 14} textAnchor="middle" dominantBaseline="central" className="fill-muted-foreground text-[14px]">{editable ? 'Editable' : 'Locked'}</text>
          </g>
        );
      })}
      <g className="stroke-muted-foreground" fill="none" strokeWidth={1.5} markerEnd="url(#stage-map-arrow)">
        <line x1={140} y1={48} x2={162} y2={48} markerEnd="url(#stage-map-arrow)" />
        <line x1={264} y1={48} x2={286} y2={48} markerEnd="url(#stage-map-arrow)" />
        <line x1={388} y1={48} x2={410} y2={48} markerEnd="url(#stage-map-arrow)" />
        <line x1={512} y1={48} x2={534} y2={48} markerEnd="url(#stage-map-arrow)" />
        <line x1={214} y1={76} x2={214} y2={168} markerEnd="url(#stage-map-arrow)" />
        <path d="M152 198 H90 V78" markerEnd="url(#stage-map-arrow)" />
        <path d="M462 76 V198 H278" markerEnd="url(#stage-map-arrow)" />
        <path d="M586 76 V116 H500 V78" markerEnd="url(#stage-map-arrow)" />
      </g>
      <rect x={40} y={262} width={14} height={14} rx={3} className="fill-success/10 stroke-success" />
      <text x={62} y={270} dominantBaseline="central" className="fill-muted-foreground text-[14px]">You can edit the text</text>
      <rect x={262} y={262} width={14} height={14} rx={3} className="fill-muted stroke-border" />
      <text x={284} y={270} dominantBaseline="central" className="fill-muted-foreground text-[14px]">Locked (comments only)</text>
      <text x={640} y={270} textAnchor="end" dominantBaseline="central" className="fill-muted-foreground text-[14px]">Steps can&apos;t be skipped</text>
    </svg>
  );
}

/** The ⓘ button that sits in the stage pill's well; shows the map on hover or keyboard focus. */
export function StageMapInfo({ stages, currentPhase, className }: { stages?: StageMapStage[]; currentPhase?: string; className?: string }) {
  return (
    <TooltipProvider delayDuration={120}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button type="button" aria-label="How stages work"
            className={cn('inline-flex h-[18px] w-[18px] items-center justify-center rounded-full text-muted-foreground outline-none transition-colors hover:bg-foreground/10 hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring', className)}>
            <Info className="h-3.5 w-3.5" aria-hidden />
          </button>
        </TooltipTrigger>
        <TooltipContent side="bottom" align="end" sideOffset={8}
          className="max-w-none rounded-xl border border-border bg-popover p-3 text-popover-foreground shadow-lg">
          <p className="mb-1 text-[12px] font-semibold">How stages work</p>
          <StageMap stages={stages} currentPhase={currentPhase} />
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
