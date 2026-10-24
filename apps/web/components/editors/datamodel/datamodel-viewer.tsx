'use client';

import { useMemo } from 'react';
import type { DataModelContent, ViewerProps } from '@/lib/editors/types';
import { parsePrisma } from './parse';
import { ERDiagram } from './er-diagram';

export default function DataModelViewer({ value, theme, compact }: ViewerProps<DataModelContent>) {
  const parsed = useMemo(() => parsePrisma(value.source), [value.source]);
  if (!parsed.ok) return <div className="p-3 text-xs text-muted-foreground">Schema has errors: {parsed.error}</div>;
  return (
    <div className={compact ? 'pointer-events-none h-full w-full' : 'h-[420px] w-full'}>
      <ERDiagram schema={parsed.schema} layout={value.layout} view={compact ? 'compact' : 'standard'} theme={theme}
        readOnly interactive={!compact} />
    </div>
  );
}
