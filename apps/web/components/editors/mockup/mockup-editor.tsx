'use client';

import { useState } from 'react';
import { Eye, Code2, Monitor, Tablet, Smartphone } from 'lucide-react';
import type { EditorHostProps, MockupContent } from '@/lib/editors/types';
import { SourcePane } from '../source-pane';
import { MockupFrame, type Viewport } from './mockup-frame';

const VP_ICONS: Record<Viewport, typeof Monitor> = { desktop: Monitor, tablet: Tablet, mobile: Smartphone };

/** Mockup editor: sandboxed preview with viewport presets, or the HTML source. */
export default function MockupEditor({ value, onChange, readOnly }: EditorHostProps<MockupContent>) {
  const [mode, setMode] = useState<'preview' | 'source'>('preview');
  const [viewport, setViewport] = useState<Viewport>('desktop');
  return (
    <div className="flex h-full min-h-[520px] flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex overflow-hidden rounded-md border text-xs">
          <button type="button" onClick={() => setMode('preview')} className={`inline-flex items-center gap-1 px-2.5 py-1 ${mode === 'preview' ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'}`}><Eye className="h-3.5 w-3.5" /> Preview</button>
          <button type="button" onClick={() => setMode('source')} className={`inline-flex items-center gap-1 px-2.5 py-1 ${mode === 'source' ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'}`}><Code2 className="h-3.5 w-3.5" /> Source</button>
        </div>
        {mode === 'preview' && (
          <div className="inline-flex overflow-hidden rounded-md border text-xs">
            {(Object.keys(VP_ICONS) as Viewport[]).map((v) => {
              const Icon = VP_ICONS[v];
              return (
                <button key={v} type="button" onClick={() => setViewport(v)} title={v}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 capitalize ${viewport === v ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'}`}>
                  <Icon className="h-3.5 w-3.5" /> {v}
                </button>
              );
            })}
          </div>
        )}
        <span className="text-xs text-muted-foreground">Runs in a sandbox — scripts can&apos;t reach the app, cookies or your session.</span>
      </div>
      {mode === 'preview' ? (
        <div className="min-h-0 flex-1 overflow-auto rounded-md bg-muted/30 p-3">
          <MockupFrame html={value.html} viewport={viewport} height={720} />
        </div>
      ) : (
        <div className="min-h-[420px] flex-1">
          <SourcePane value={value.html} onChange={(html) => onChange({ html })} readOnly={readOnly} placeholder="<!doctype html>…" />
        </div>
      )}
    </div>
  );
}
