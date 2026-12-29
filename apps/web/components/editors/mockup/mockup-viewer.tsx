'use client';

import { useEffect, useRef, useState } from 'react';
import { Crosshair, Maximize2, Minimize2, Monitor, Smartphone, Tablet } from 'lucide-react';
import type { MockupContent, ViewerProps } from '@/lib/editors/types';
import { MOCKUP_POINT_EVENT } from '@/lib/visual-anchor';
import { MockupFrame, VIEWPORTS, type Viewport } from './mockup-frame';

const VP_ICONS: Record<Viewport, typeof Monitor> = { desktop: Monitor, tablet: Tablet, mobile: Smartphone };

/**
 * A mockup in a document. Sized to its content (the frame measures it), with a device toggle
 * (desktop / tablet / phone — real widths, so the mockup's media queries apply) and a full-size view
 * for reading a desktop mockup at 1:1. The full-size view is the same frame, restyled in place rather
 * than moved, so the mockup doesn't reload and point-and-comment keeps working in it.
 */
export default function MockupViewer({ value, compact }: ViewerProps<MockupContent>) {
  const [viewport, setViewport] = useState<Viewport>('desktop');
  const [expanded, setExpanded] = useState(false);
  const [pointing, setPointing] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!expanded) { setPointing(false); return; }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') setExpanded(false); };
    window.addEventListener('keydown', onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => { window.removeEventListener('keydown', onKey); document.body.style.overflow = overflow; };
  }, [expanded]);

  if (compact) {
    return <div className="pointer-events-none h-full w-full"><MockupFrame html={value.html} fit height={800} /></div>;
  }

  return (
    <div ref={root} data-mockup-viewer={expanded ? 'expanded' : ''}
      role={expanded ? 'dialog' : undefined} aria-modal={expanded || undefined} aria-label={expanded ? 'Mockup, full size' : undefined}
      className={expanded ? 'fixed inset-0 z-[60] flex flex-col gap-3 bg-background/95 p-4 backdrop-blur-sm' : ''}>
      <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
        <div className="inline-flex overflow-hidden rounded-md border bg-card" role="group" aria-label="Device">
          {(Object.keys(VP_ICONS) as Viewport[]).map((v) => {
            const Icon = VP_ICONS[v];
            return (
              <button key={v} type="button" onClick={() => setViewport(v)} aria-pressed={viewport === v}
                title={`${VIEWPORTS[v].label} (${VIEWPORTS[v].width}px)`}
                className={`inline-flex items-center gap-1 px-2 py-1 ${viewport === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:bg-muted'}`}>
                <Icon className="h-3.5 w-3.5" /><span className={expanded ? '' : 'sr-only sm:not-sr-only'}>{VIEWPORTS[v].label}</span>
              </button>
            );
          })}
        </div>
        <button type="button" onClick={() => setExpanded((x) => !x)} data-mockup-expand
          className="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground">
          {expanded ? <><Minimize2 className="h-3.5 w-3.5" /> Close full size</> : <><Maximize2 className="h-3.5 w-3.5" /> Full size</>}
        </button>
        {expanded && root.current?.closest('[data-visual-commentable]') && (
          pointing ? (
            <span className="inline-flex items-center gap-1 rounded-md bg-primary/10 px-2 py-1 font-medium text-primary">
              <Crosshair className="h-3.5 w-3.5" /> Click an element in the mockup
            </span>
          ) : (
            <button type="button" data-mockup-point
              onClick={() => { setPointing(true); root.current?.dispatchEvent(new CustomEvent(MOCKUP_POINT_EVENT, { bubbles: true })); }}
              className="inline-flex items-center gap-1 rounded-md border bg-card px-2 py-1 text-muted-foreground hover:bg-muted hover:text-foreground">
              <Crosshair className="h-3.5 w-3.5" /> Point to comment
            </button>
          )
        )}
      </div>
      <div className={expanded ? 'min-h-0 flex-1 overflow-auto' : ''}>
        <MockupFrame html={value.html} viewport={viewport} height={600} annotatable
          // Picking an element or opening a pin shows its comment under the block: leave full size for it.
          onBridgeMessage={(d) => {
            if (d.type === 'picked' || d.type === 'cancelled') setPointing(false);
            if (d.type === 'picked' || d.type === 'open') setExpanded(false);
          }} />
      </div>
    </div>
  );
}
