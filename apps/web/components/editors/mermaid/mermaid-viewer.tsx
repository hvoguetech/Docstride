'use client';

import type { MermaidContent, ViewerProps } from '@/lib/editors/types';
import { MermaidDiagram } from './mermaid-diagram';

export default function MermaidViewer({ value, theme, compact }: ViewerProps<MermaidContent>) {
  return (
    <div className={compact ? 'pointer-events-none h-full w-full overflow-hidden p-2' : 'p-3'}>
      {/* Thumbnails: fit the whole diagram in the card (the SVG's viewBox keeps its aspect ratio). */}
      <MermaidDiagram source={value.source} theme={theme}
        className={compact ? 'flex h-full w-full items-center justify-center [&_svg]:h-full [&_svg]:w-full' : undefined} />
    </div>
  );
}
