'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { withAnnotationBridge } from './annotation-bridge';

/**
 * Sandboxed mockup preview. The HTML runs in an <iframe srcdoc sandbox="allow-scripts"> WITHOUT
 * allow-same-origin, so it gets an opaque origin: it cannot read the app's cookies, localStorage,
 * auth token or DOM, and cannot navigate the top window. Mockup HTML is never inserted into the
 * app's own DOM.
 */
export const VIEWPORTS = {
  desktop: { label: 'Desktop', width: 1280 },
  tablet: { label: 'Tablet', width: 820 },
  mobile: { label: 'Mobile', width: 390 },
} as const;
export type Viewport = keyof typeof VIEWPORTS;

const MIN_HEIGHT = 160;
const MAX_HEIGHT = 2400;

export function MockupFrame({
  html, viewport = 'desktop', height = 640, title = 'Mockup preview', fit = false, annotatable = false, onBridgeMessage,
}: {
  html: string;
  viewport?: Viewport;
  height?: number;
  title?: string;
  /** Fill the container (thumbnails): scale to its width and clip to its height. */
  fit?: boolean;
  /** Add the point-and-comment bridge (annotation-bridge.ts) so the reading surface can pin comments
   *  to elements inside the mockup. Passive until the page asks it to pick. */
  annotatable?: boolean;
  /** Messages the bridge in THIS frame posts (picked / open / …) — e.g. to close a full-size view. */
  onBridgeMessage?: (data: { type: string; [k: string]: unknown }) => void;
}) {
  const width = VIEWPORTS[viewport].width;
  // The device viewport is rendered at its real width (so media queries behave) and scaled down —
  // never up — to the space available. Measured in a layout effect, re-measured on resize.
  const box = useRef<HTMLDivElement>(null);
  const [avail, setAvail] = useState<number | null>(null);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setAvail(el.clientWidth);
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const scale = avail ? Math.min(1, avail / width) : 1;
  const doc = useMemo(() => (annotatable ? withAnnotationBridge(html) : html), [annotatable, html]);

  // An annotatable frame sizes itself to its content: the bridge reports the content's height.
  // `height` is the starting size until the first report. Clamped so a runaway page can't grow forever.
  const iframe = useRef<HTMLIFrameElement>(null);
  const [contentHeight, setContentHeight] = useState<number | null>(null);
  const onMsg = useRef(onBridgeMessage);
  onMsg.current = onBridgeMessage;
  useEffect(() => {
    if (!annotatable) return;
    const onMessage = (e: MessageEvent) => {
      const d = e.data;
      if (!d || d.source !== 'docstride-mockup' || !iframe.current || e.source !== iframe.current.contentWindow) return;
      if (d.type === 'size' && typeof d.height === 'number' && Number.isFinite(d.height)) {
        setContentHeight(Math.min(MAX_HEIGHT, Math.max(MIN_HEIGHT, Math.round(d.height))));
      }
      onMsg.current?.(d);
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [annotatable]);
  useEffect(() => { setContentHeight(null); }, [doc]);   // a new document reloads the frame, which reports again
  const frameHeight = annotatable && !fit && contentHeight ? contentHeight : height;

  const frame = (
    <iframe
      ref={iframe}
      title={title}
      srcDoc={doc}
      data-mockup-frame={annotatable ? '' : undefined}
      sandbox="allow-scripts"
      referrerPolicy="no-referrer"
      className="block origin-top-left border-0 bg-white"
      style={{ width, height: frameHeight, transform: scale === 1 ? undefined : `scale(${scale})` }}
    />
  );
  if (fit) {
    return <div ref={box} className="relative h-full w-full overflow-hidden bg-white">{frame}</div>;
  }
  return (
    <div ref={box} className="w-full">
      <div className="mx-auto overflow-hidden rounded-md border bg-white shadow-sm"
        style={{ width: Math.round(width * scale), height: Math.round(frameHeight * scale) }}>
        {frame}
      </div>
    </div>
  );
}
