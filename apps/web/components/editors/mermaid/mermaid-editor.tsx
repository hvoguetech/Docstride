'use client';

import { useState } from 'react';
import { AlertTriangle, Download, Image as ImageIcon } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import type { EditorHostProps, MermaidContent } from '@/lib/editors/types';
import { SourcePane } from '../source-pane';
import { MermaidDiagram } from './mermaid-diagram';
import { downloadBlob, svgToPng } from '../download';

/** Mermaid artifact editor: source on the left, live diagram on the right (300 ms debounce). */
export default function MermaidEditor({ value, onChange, readOnly, theme }: EditorHostProps<MermaidContent>) {
  const [error, setError] = useState<{ message: string; line: number | null } | null>(null);
  const [svg, setSvg] = useState<string | null>(null);

  return (
    <div className="flex h-full min-h-[480px] flex-col gap-2">
      <div className="flex items-center gap-2">
        <span className="text-xs text-muted-foreground">Flowchart, sequence, class, ER and state diagrams — see mermaid.js.org</span>
        <div className="flex-1" />
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" disabled={!svg}
          onClick={() => svg && downloadBlob(svg, 'diagram.svg', 'image/svg+xml')}>
          <Download className="h-3.5 w-3.5" /> SVG
        </Button>
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" disabled={!svg}
          onClick={async () => {
            if (!svg) return;
            try {
              downloadBlob(await svgToPng(svg, theme === 'dark' ? '#0b0b0f' : '#ffffff'), 'diagram.png', 'image/png');
            } catch (e: any) {
              toast.error(`PNG export failed: ${e?.message || e}`);
            }
          }}>
          <ImageIcon className="h-3.5 w-3.5" /> PNG
        </Button>
      </div>
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 lg:grid-cols-2">
        <div className="flex min-h-[260px] flex-col gap-2">
          <SourcePane value={value.source} onChange={(source) => onChange({ source })} readOnly={readOnly}
            errorLine={error?.line ?? null} placeholder="flowchart TD&#10;  A --> B" />
          {error && (
            <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs text-amber-700 dark:text-amber-300">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <pre className="whitespace-pre-wrap font-mono">{error.line ? `Line ${error.line}: ` : ''}{error.message}</pre>
            </div>
          )}
        </div>
        <div className="min-h-[260px] overflow-auto rounded-md border bg-card p-4">
          <MermaidDiagram source={value.source} theme={theme} debounceMs={300} onError={setError} onSvg={setSvg} />
        </div>
      </div>
    </div>
  );
}
