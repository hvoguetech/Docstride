'use client';

import * as React from 'react';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from './tooltip';

// Short hover/focus label for icon-only buttons. Wraps a single child that forwards refs — a
// <Button>, or a Radix `…Trigger asChild` (e.g. a DropdownMenuTrigger) — and brings its own
// provider, so it works anywhere without an app-wide <TooltipProvider>.
export function IconTooltip({
  label,
  side = 'top',
  children,
}: {
  label: React.ReactNode;
  side?: 'top' | 'right' | 'bottom' | 'left';
  children: React.ReactElement;
}) {
  return (
    <TooltipProvider delayDuration={250}>
      <Tooltip>
        <TooltipTrigger asChild>{children}</TooltipTrigger>
        <TooltipContent side={side} className="px-2 py-1 text-xs">
          {label}
        </TooltipContent>
      </Tooltip>
    </TooltipProvider>
  );
}
