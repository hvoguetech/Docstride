'use client';

import { useEffect, useState } from 'react';
import { exportToSvg } from '@excalidraw/excalidraw';
import { PenTool } from 'lucide-react';
import type { ExcalidrawContent, ViewerProps } from '@/lib/editors/types';

/** Read-only drawing preview, rendered to a static SVG (no editor UI). */
export default function ExcalidrawViewer({ value, theme, compact }: ViewerProps<ExcalidrawContent>) {
  const [svg, setSvg] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    if (!value.elements.length) { setSvg(null); return; }
    exportToSvg({
      elements: value.elements as any,
      appState: { ...value.appState, exportWithDarkMode: theme === 'dark', exportBackground: true } as any,
      files: value.files as any,
    }).then((el: SVGSVGElement) => { if (!cancelled) setSvg(new XMLSerializer().serializeToString(el)); }).catch(() => setSvg(null));
    return () => { cancelled = true; };
  }, [value, theme]);

  if (!value.elements.length) {
    return <div className="flex h-full min-h-[120px] items-center justify-center gap-2 text-xs text-muted-foreground"><PenTool className="h-4 w-4" /> Empty drawing</div>;
  }
  return (
    <div
      className={compact ? 'pointer-events-none flex h-full w-full items-center justify-center overflow-hidden p-2 [&_svg]:h-auto [&_svg]:max-h-full [&_svg]:max-w-full' : 'flex justify-center overflow-auto [&_svg]:h-auto [&_svg]:max-w-full'}
      // exportToSvg output is a static drawing produced by Excalidraw from scene data.
      dangerouslySetInnerHTML={{ __html: svg ?? '' }}
    />
  );
}
