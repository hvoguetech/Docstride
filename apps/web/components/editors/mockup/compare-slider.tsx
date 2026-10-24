'use client';

import { useRef, useState } from 'react';
import { MockupFrame, type Viewport, VIEWPORTS } from './mockup-frame';

/** Before / After compare: two sandboxed frames with a draggable divider. */
export function CompareSlider({
  before, after, beforeLabel = 'Before', afterLabel = 'After', viewport = 'desktop', height = 600,
}: {
  before: string;
  after: string;
  beforeLabel?: string;
  afterLabel?: string;
  viewport?: Viewport;
  height?: number;
}) {
  const [pos, setPos] = useState(50);
  const [dragging, setDragging] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const width = VIEWPORTS[viewport].width;

  const move = (clientX: number) => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return;
    setPos(Math.min(100, Math.max(0, ((clientX - r.left) / r.width) * 100)));
  };
  const startDrag = (e: React.PointerEvent) => {
    e.preventDefault();
    setDragging(true);
    const onMove = (ev: PointerEvent) => move(ev.clientX);
    const onUp = () => { setDragging(false); window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp); };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  return (
    <div className="mx-auto overflow-auto rounded-md border" style={{ maxWidth: '100%', width }}>
      <div ref={box} className="relative select-none" style={{ width, height }}>
        <div className="absolute inset-0"><MockupFrame html={after} viewport={viewport} height={height} title={afterLabel} /></div>
        <div className="absolute inset-y-0 left-0 overflow-hidden" style={{ width: `${pos}%` }}>
          <div style={{ width }}><MockupFrame html={before} viewport={viewport} height={height} title={beforeLabel} /></div>
        </div>
        {/* While dragging, a transparent overlay keeps the iframes from swallowing pointer events. */}
        {dragging && <div className="absolute inset-0 z-20 cursor-ew-resize" />}
        <div className="absolute inset-y-0 z-10 w-6 -translate-x-1/2 cursor-ew-resize" style={{ left: `${pos}%` }}
          onPointerDown={startDrag} role="slider" aria-label="Compare position" aria-valuenow={Math.round(pos)}
          aria-valuemin={0} aria-valuemax={100} tabIndex={0}
          onKeyDown={(e) => { if (e.key === 'ArrowLeft') setPos((p) => Math.max(0, p - 5)); if (e.key === 'ArrowRight') setPos((p) => Math.min(100, p + 5)); }}>
          <div className="mx-auto h-full w-0.5 bg-primary" />
          <div className="absolute left-1/2 top-1/2 h-8 w-8 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-primary bg-background shadow" />
        </div>
        <span className="absolute left-2 top-2 z-10 rounded bg-black/70 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-white">{beforeLabel}</span>
        <span className="absolute right-2 top-2 z-10 rounded bg-black/70 px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-white">{afterLabel}</span>
      </div>
    </div>
  );
}
