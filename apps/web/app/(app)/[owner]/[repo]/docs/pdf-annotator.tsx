'use client';

/**
 * In-app PDF annotator (DMS content-capture: PDF manager).
 *
 * Renders a PDF with pdfjs and lays a coordinate-accurate overlay on each page. Users add
 * highlights (click-drag) and notes (click), stored as a separate layer via the annotations API —
 * the original PDF is never touched. "Export flattened PDF" burns them into a shareable copy.
 *
 * Coordinates are normalized to the page (0..1, origin top-left) so they survive any render scale.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Highlighter, StickyNote, MousePointer2, Download, Loader2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { getToken } from '@/lib/use-api';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

// pdfjs worker: load the matching version from the CDN (keeps it out of the bundler; can be
// self-hosted later by pointing this at a local asset).
const PDFJS_VERSION = '4.4.168';
const WORKER_SRC = `https://unpkg.com/pdfjs-dist@${PDFJS_VERSION}/build/pdf.worker.min.mjs`;

type Tool = 'select' | 'highlight' | 'note';
interface Ann { id: string; page: number; type: string; x: number; y: number; w: number; h: number; color?: string | null; body?: string | null; author_username?: string | null }
interface PageDim { index: number; width: number; height: number }

const COLOR = '#f6c343';

export function PdfAnnotator({ owner, repo, fileId, fileName, blobUrl }: {
  owner: string; repo: string; fileId: string; fileName: string; blobUrl: string;
}) {
  const apiBase = `${API_URL}/api/v1/repos/${owner}/${repo}/folders/files/${fileId}/annotations`;
  const docRef = useRef<any>(null);
  const canvasRefs = useRef<(HTMLCanvasElement | null)[]>([]);
  const [pages, setPages] = useState<PageDim[]>([]);
  const [anns, setAnns] = useState<Ann[]>([]);
  const [tool, setTool] = useState<Tool>('select');
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [drag, setDrag] = useState<{ page: number; x0: number; y0: number; x1: number; y1: number } | null>(null);

  const authHeaders = useCallback((): Record<string, string> => {
    const t = getToken();
    return t ? { Authorization: `Bearer ${t}`, 'Content-Type': 'application/json' } : { 'Content-Type': 'application/json' };
  }, []);

  const loadAnns = useCallback(async () => {
    try {
      const res = await fetch(apiBase, { headers: authHeaders() });
      if (res.ok) setAnns((await res.json()).annotations || []);
    } catch { /* non-fatal */ }
  }, [apiBase, authHeaders]);

  // Render the PDF once the blob URL is available.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        const pdfjs: any = await import('pdfjs-dist');
        pdfjs.GlobalWorkerOptions.workerSrc = WORKER_SRC;
        const doc = await pdfjs.getDocument(blobUrl).promise;
        if (cancelled) return;
        docRef.current = doc;
        const dims: PageDim[] = [];
        const containerW = 820;
        for (let i = 0; i < doc.numPages; i++) {
          const page = await doc.getPage(i + 1);
          const base = page.getViewport({ scale: 1 });
          const scale = Math.min(1.6, containerW / base.width);
          const vp = page.getViewport({ scale });
          dims.push({ index: i, width: Math.floor(vp.width), height: Math.floor(vp.height) });
        }
        if (!cancelled) setPages(dims);
      } catch (e: any) {
        if (!cancelled) toast.error(e?.message || 'Could not render PDF');
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [blobUrl]);

  useEffect(() => { loadAnns(); }, [loadAnns]);

  // Paint each page into its canvas once the canvas elements exist.
  useEffect(() => {
    const doc = docRef.current;
    if (!doc || pages.length === 0) return;
    let cancelled = false;
    (async () => {
      for (const p of pages) {
        const canvas = canvasRefs.current[p.index];
        if (!canvas) continue;
        const page = await doc.getPage(p.index + 1);
        const base = page.getViewport({ scale: 1 });
        const scale = p.width / base.width;
        const vp = page.getViewport({ scale });
        canvas.width = p.width; canvas.height = p.height;
        const ctx = canvas.getContext('2d');
        if (!ctx || cancelled) continue;
        await page.render({ canvasContext: ctx, viewport: vp }).promise;
      }
    })();
    return () => { cancelled = true; };
  }, [pages]);

  const post = async (body: any) => {
    try {
      const res = await fetch(apiBase, { method: 'POST', headers: authHeaders(), body: JSON.stringify(body) });
      if (!res.ok) throw new Error(`(${res.status})`);
      loadAnns();
    } catch (e: any) { toast.error(e?.message || 'Could not save annotation'); }
  };

  const del = async (id: string) => {
    try {
      await fetch(`${apiBase}/${id}`, { method: 'DELETE', headers: authHeaders() });
      setAnns((a) => a.filter((x) => x.id !== id));
    } catch { toast.error('Could not delete'); }
  };

  const rel = (e: React.PointerEvent, dim: PageDim) => {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { x: (e.clientX - r.left) / dim.width, y: (e.clientY - r.top) / dim.height };
  };

  const onDown = (e: React.PointerEvent, dim: PageDim) => {
    if (tool === 'highlight') {
      const { x, y } = rel(e, dim);
      setDrag({ page: dim.index, x0: x, y0: y, x1: x, y1: y });
    } else if (tool === 'note') {
      const { x, y } = rel(e, dim);
      const body = window.prompt('Note');
      if (body && body.trim()) post({ page: dim.index, type: 'note', x, y, body: body.trim(), color: COLOR });
    }
  };
  const onMove = (e: React.PointerEvent, dim: PageDim) => {
    if (drag && drag.page === dim.index) { const { x, y } = rel(e, dim); setDrag({ ...drag, x1: x, y1: y }); }
  };
  const onUp = () => {
    if (drag) {
      const x = Math.min(drag.x0, drag.x1), y = Math.min(drag.y0, drag.y1);
      const w = Math.abs(drag.x1 - drag.x0), h = Math.abs(drag.y1 - drag.y0);
      if (w > 0.005 && h > 0.005) post({ page: drag.page, type: 'highlight', x, y, w, h, color: COLOR });
      setDrag(null);
    }
  };

  const exportPdf = async () => {
    setExporting(true);
    try {
      const res = await fetch(`${apiBase}/export`, { headers: authHeaders() });
      if (!res.ok) throw new Error(`Export failed (${res.status})`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = `${fileName.replace(/\.pdf$/i, '')}-annotated.pdf`;
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(url);
    } catch (e: any) { toast.error(e?.message || 'Could not export'); }
    finally { setExporting(false); }
  };

  const toolBtn = (t: Tool, icon: React.ReactNode, label: string) => (
    <Button size="sm" variant={tool === t ? 'default' : 'outline'} className="h-8 text-xs" onClick={() => setTool(t)} title={label}>
      {icon}<span className="ml-1 hidden sm:inline">{label}</span>
    </Button>
  );

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b bg-background px-3 py-2">
        {toolBtn('select', <MousePointer2 className="h-3.5 w-3.5" />, 'Select')}
        {toolBtn('highlight', <Highlighter className="h-3.5 w-3.5" />, 'Highlight')}
        {toolBtn('note', <StickyNote className="h-3.5 w-3.5" />, 'Note')}
        <span className="ml-1 text-xs text-muted-foreground">
          {tool === 'highlight' ? 'Drag on the page' : tool === 'note' ? 'Click to place a note' : `${anns.length} annotation${anns.length === 1 ? '' : 's'}`}
        </span>
        <Button size="sm" variant="outline" className="ml-auto h-8 text-xs" onClick={exportPdf} disabled={exporting}>
          {exporting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Download className="mr-1 h-3.5 w-3.5" />}
          Export flattened PDF
        </Button>
      </div>

      <div className="min-h-0 flex-1 overflow-auto bg-muted/30 p-4">
        {loading && (
          <div className="flex h-40 items-center justify-center"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>
        )}
        <div className="mx-auto flex flex-col items-center gap-4">
          {pages.map((p) => (
            <div key={p.index} className="relative shadow-sm" style={{ width: p.width, height: p.height }}>
              <canvas ref={(el) => { canvasRefs.current[p.index] = el; }} className="block" />
              <div
                className="absolute inset-0"
                style={{ cursor: tool === 'select' ? 'default' : 'crosshair' }}
                onPointerDown={(e) => onDown(e, p)}
                onPointerMove={(e) => onMove(e, p)}
                onPointerUp={onUp}
              >
                {anns.filter((a) => a.page === p.index).map((a) => (
                  a.type === 'highlight' ? (
                    <div key={a.id} className="group absolute" style={{
                      left: a.x * p.width, top: a.y * p.height, width: a.w * p.width, height: a.h * p.height,
                      background: (a.color || COLOR) + '59', border: `1px solid ${a.color || COLOR}`,
                    }}>
                      {tool === 'select' && (
                        <button className="absolute -right-2 -top-2 hidden rounded-full bg-background p-0.5 shadow group-hover:block"
                          onClick={(e) => { e.stopPropagation(); del(a.id); }} title="Delete"><Trash2 className="h-3 w-3 text-red-600" /></button>
                      )}
                    </div>
                  ) : (
                    <div key={a.id} className="group absolute -translate-x-1/2 -translate-y-1/2" style={{ left: a.x * p.width, top: a.y * p.height }}>
                      <div className="flex h-5 w-5 items-center justify-center rounded-full text-white shadow" style={{ background: a.color || COLOR }} title={a.body || 'note'}>
                        <StickyNote className="h-3 w-3" />
                      </div>
                      {a.body && (
                        <div className="pointer-events-none absolute left-6 top-0 z-10 hidden max-w-[220px] rounded bg-foreground px-2 py-1 text-[11px] text-background group-hover:block">
                          {a.body}
                        </div>
                      )}
                      {tool === 'select' && (
                        <button className="absolute -right-2 -top-2 hidden rounded-full bg-background p-0.5 shadow group-hover:block"
                          onClick={(e) => { e.stopPropagation(); del(a.id); }} title="Delete"><Trash2 className="h-3 w-3 text-red-600" /></button>
                      )}
                    </div>
                  )
                ))}
                {drag && drag.page === p.index && (
                  <div className="absolute border-2 border-dashed" style={{
                    left: Math.min(drag.x0, drag.x1) * p.width, top: Math.min(drag.y0, drag.y1) * p.height,
                    width: Math.abs(drag.x1 - drag.x0) * p.width, height: Math.abs(drag.y1 - drag.y0) * p.height,
                    borderColor: COLOR, background: COLOR + '33',
                  }} />
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
