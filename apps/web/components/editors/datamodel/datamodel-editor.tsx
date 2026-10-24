'use client';

import { useMemo, useRef, useState } from 'react';
import { AlertTriangle, Plus, Download, Image as ImageIcon, LayoutGrid, Code2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';
import { Input } from '@/components/ui/input';
import type { DataModelContent, EditorHostProps } from '@/lib/editors/types';
import { SourcePane } from '../source-pane';
import { downloadBlob, svgToPng } from '../download';
import { renderMermaid } from '@/lib/mermaid';
import { parsePrisma, addEntity, toMermaidEr, type DMSchema } from './parse';
import { toPostgresSql } from './to-sql';
import { ERDiagram, type FieldView } from './er-diagram';

/** Data model editor: Prisma source + ER diagram (drag to arrange; positions are saved). */
export default function DataModelEditor({ value, onChange, readOnly, theme }: EditorHostProps<DataModelContent>) {
  const [view, setView] = useState<FieldView>('standard');
  const [showSource, setShowSource] = useState(true);
  const [newEntity, setNewEntity] = useState<string | null>(null); // inline "Add entity" name, null = closed
  const submitEntity = () => {
    const name = (newEntity || '').trim();
    if (name) onChange({ ...value, source: addEntity(value.source, name) });
    setNewEntity(null);
  };
  const lastGood = useRef<DMSchema>({ entities: [], relations: [] });
  const parsed = useMemo(() => parsePrisma(value.source), [value.source]);
  if (parsed.ok) lastGood.current = parsed.schema;
  const schema = parsed.ok ? parsed.schema : lastGood.current;
  const models = schema.entities.filter((e) => e.kind === 'model').length;

  const exportPng = async () => {
    try {
      const res = await renderMermaid(toMermaidEr(schema), { dark: theme === 'dark' });
      if (!res.ok) throw new Error(res.error);
      downloadBlob(await svgToPng(res.svg, theme === 'dark' ? '#0b0b0f' : '#ffffff'), 'data-model.png', 'image/png');
    } catch (e: any) {
      toast.error(`PNG export failed: ${e?.message || e}`);
    }
  };

  return (
    <div className="flex h-full min-h-[520px] flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        {newEntity === null ? (
          <Button size="sm" className="h-7 gap-1 text-xs" disabled={readOnly} onClick={() => setNewEntity('')}>
            <Plus className="h-3.5 w-3.5" /> Add entity
          </Button>
        ) : (
          <form className="flex items-center gap-1" onSubmit={(e) => { e.preventDefault(); submitEntity(); }}>
            <Input autoFocus value={newEntity} onChange={(e) => setNewEntity(e.target.value)} placeholder="Entity name, e.g. Order"
              onKeyDown={(e) => { if (e.key === 'Escape') setNewEntity(null); }} className="h-7 w-44 text-xs" aria-label="New entity name" />
            <Button type="submit" size="sm" className="h-7 text-xs" disabled={!newEntity.trim()}>Add</Button>
            <Button type="button" variant="ghost" size="sm" className="h-7 text-xs" onClick={() => setNewEntity(null)}>Cancel</Button>
          </form>
        )}
        <div className="inline-flex overflow-hidden rounded-md border text-xs">
          {(['compact', 'standard', 'full'] as FieldView[]).map((v) => (
            <button key={v} type="button" onClick={() => setView(v)}
              className={`px-2.5 py-1 capitalize ${view === v ? 'bg-primary text-primary-foreground' : 'hover:bg-muted'}`}>{v}</button>
          ))}
        </div>
        <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs" onClick={() => setShowSource((s) => !s)}>
          <Code2 className="h-3.5 w-3.5" /> {showSource ? 'Hide source' : 'Show source'}
        </Button>
        <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs" disabled={readOnly || !Object.keys(value.layout).length}
          onClick={() => onChange({ ...value, layout: {} })} title="Forget saved positions and auto-arrange">
          <LayoutGrid className="h-3.5 w-3.5" /> Auto-arrange
        </Button>
        <span className="text-xs text-muted-foreground">{models} entities · {schema.relations.length} relationships</span>
        <div className="flex-1" />
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" disabled={!parsed.ok}
          onClick={() => downloadBlob(toPostgresSql(schema), 'schema.sql', 'text/sql')}>
          <Download className="h-3.5 w-3.5" /> SQL
        </Button>
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs" disabled={!parsed.ok || models === 0} onClick={exportPng}>
          <ImageIcon className="h-3.5 w-3.5" /> PNG
        </Button>
      </div>
      <div className={`grid min-h-0 flex-1 gap-3 ${showSource ? 'grid-cols-1 lg:grid-cols-[minmax(280px,2fr)_3fr]' : 'grid-cols-1'}`}>
        {showSource && (
          <div className="flex min-h-[260px] flex-col gap-2">
            <SourcePane value={value.source} onChange={(source) => onChange({ ...value, source })} readOnly={readOnly}
              errorLine={parsed.ok ? null : parsed.line} placeholder="model User { id String @id }" />
            {!parsed.ok && (
              <div className="flex items-start gap-2 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs text-amber-700 dark:text-amber-300">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                <span>{parsed.line ? `Line ${parsed.line}: ` : ''}{parsed.error} — showing the last valid diagram.</span>
              </div>
            )}
          </div>
        )}
        <div className="min-h-[360px] overflow-hidden rounded-md border bg-card">
          <ERDiagram schema={schema} layout={value.layout} view={view} theme={theme} readOnly={readOnly}
            onLayoutChange={(layout) => onChange({ ...value, layout })} />
        </div>
      </div>
    </div>
  );
}
