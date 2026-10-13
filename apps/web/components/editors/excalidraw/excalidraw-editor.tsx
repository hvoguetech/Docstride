'use client';

/**
 * Excalidraw drawing editor. The scene is stored as {elements, appState (a small, serializable
 * subset), files}. Excalidraw fires onChange on every pointer move, so we only report a change
 * when the elements' version hash or the file set actually changes.
 */
import { useCallback, useMemo, useRef, useState } from 'react';
import { Excalidraw, convertToExcalidrawElements, hashElementsVersion, exportToBlob, exportToSvg } from '@excalidraw/excalidraw';
import '@excalidraw/excalidraw/index.css';
import { Workflow, Download, Image as ImageIcon, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import type { EditorHostProps, ExcalidrawContent } from '@/lib/editors/types';
import { downloadBlob } from '../download';

const KEEP_APP_STATE = ['viewBackgroundColor', 'gridSize', 'gridModeEnabled'] as const;

export function pickAppState(appState: Record<string, any>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const k of KEEP_APP_STATE) if (appState[k] !== undefined) out[k] = appState[k];
  return out;
}

export default function ExcalidrawEditor({ value, onChange, readOnly, theme }: EditorHostProps<ExcalidrawContent>) {
  const apiRef = useRef<any>(null);
  const lastHash = useRef<number | null>(null);
  const lastFiles = useRef<number>(Object.keys(value.files || {}).length);
  const [mermaidOpen, setMermaidOpen] = useState(false);
  const [mermaidSrc, setMermaidSrc] = useState('flowchart LR\n  Client --> Gateway --> Service --> DB[(Database)]');
  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const initialData = useMemo(() => ({
    elements: value.elements as any,
    appState: { ...value.appState, collaborators: new Map() } as any,
    files: value.files as any,
    scrollToContent: true,
  }), []); // eslint-disable-line react-hooks/exhaustive-deps -- initial scene only; Excalidraw owns state afterwards

  const handleChange = useCallback((elements: readonly any[], appState: any, files: any) => {
    if (readOnly) return;
    const hash = hashElementsVersion(elements);
    const fileCount = Object.keys(files || {}).length;
    if (lastHash.current === null) { lastHash.current = hash; lastFiles.current = fileCount; return; }
    if (hash === lastHash.current && fileCount === lastFiles.current) return;
    lastHash.current = hash;
    lastFiles.current = fileCount;
    onChange({ elements: elements.filter((e) => !e.isDeleted), appState: pickAppState(appState), files: files || {} });
  }, [onChange, readOnly]);

  const importMermaid = async () => {
    setImporting(true);
    setImportError(null);
    try {
      const { parseMermaidToExcalidraw } = await import('@excalidraw/mermaid-to-excalidraw');
      // Labels are measured when converted — wait for Excalidraw's hand-drawn font first, otherwise
      // they are sized with a fallback font and render clipped once Excalifont arrives.
      await document.fonts.load('16px Excalifont').catch(() => undefined);
      const { elements, files } = await parseMermaidToExcalidraw(mermaidSrc, { themeVariables: { fontSize: '16px' } });
      const converted = convertToExcalidrawElements(elements as any);
      const api = apiRef.current;
      if (api) {
        api.updateScene({ elements: [...api.getSceneElements(), ...converted] });
        if (files) api.addFiles(Object.values(files));
        api.scrollToContent(converted, { fitToContent: true });
      }
      setMermaidOpen(false);
    } catch (e: any) {
      setImportError(String(e?.message || e));
    } finally {
      setImporting(false);
    }
  };

  const exportImage = async (kind: 'png' | 'svg') => {
    const api = apiRef.current;
    if (!api) return;
    const opts = { elements: api.getSceneElements(), appState: { ...api.getAppState(), exportWithDarkMode: theme === 'dark' }, files: api.getFiles() };
    try {
      if (kind === 'png') downloadBlob(await exportToBlob({ ...opts, mimeType: 'image/png' }), 'drawing.png', 'image/png');
      else downloadBlob(new XMLSerializer().serializeToString(await exportToSvg(opts)), 'drawing.svg', 'image/svg+xml');
    } catch (e: any) {
      toast.error(`${kind.toUpperCase()} export failed: ${e?.message || e}`);
    }
  };

  return (
    <div className="flex h-full min-h-[560px] flex-col gap-2">
      <div className="flex items-center gap-2">
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" disabled={readOnly} onClick={() => setMermaidOpen(true)}>
          <Workflow className="h-3.5 w-3.5" /> Import Mermaid
        </Button>
        <div className="flex-1" />
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={() => exportImage('svg')}><Download className="h-3.5 w-3.5" /> SVG</Button>
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" onClick={() => exportImage('png')}><ImageIcon className="h-3.5 w-3.5" /> PNG</Button>
      </div>
      <div className="min-h-[520px] flex-1 overflow-hidden rounded-md border">
        <Excalidraw
          excalidrawAPI={(api) => { apiRef.current = api; }}
          initialData={initialData}
          onChange={handleChange}
          viewModeEnabled={readOnly}
          theme={theme}
          UIOptions={{ canvasActions: { loadScene: false, saveToActiveFile: false, export: false } }}
        />
      </div>
      <Dialog open={mermaidOpen} onOpenChange={setMermaidOpen}>
        <DialogContent className="max-w-lg">
          <DialogHeader>
            <DialogTitle>Import Mermaid</DialogTitle>
            <DialogDescription>Paste a Mermaid flowchart; it becomes editable Excalidraw shapes.</DialogDescription>
          </DialogHeader>
          <textarea value={mermaidSrc} onChange={(e) => setMermaidSrc(e.target.value)} rows={8} spellCheck={false}
            className="w-full rounded-md border bg-muted/20 p-2 font-mono text-xs outline-none" />
          {importError && <p className="text-xs text-red-500">{importError}</p>}
          <DialogFooter>
            <Button variant="ghost" onClick={() => setMermaidOpen(false)}>Cancel</Button>
            <Button onClick={importMermaid} disabled={importing || !mermaidSrc.trim()}>
              {importing && <Loader2 className="mr-2 h-4 w-4 animate-spin" />} Import
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
