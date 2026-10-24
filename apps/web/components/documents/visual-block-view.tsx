'use client';

import { useMemo } from 'react';
import { getBlock } from '@/lib/editors/registry';
import type { BlockKind } from '@/lib/editors/types';

/** Read-only render of a visual block's fence body — shared by the editor node view and the read view. */
export function VisualBlockView({ kind, source, dark }: { kind: BlockKind; source: string; dark: boolean }) {
  const def = getBlock(kind);
  const value = useMemo(() => def.fromSource(source), [def, source]);
  const Viewer = def.Viewer as React.ComponentType<{ value: unknown; theme: 'light' | 'dark' }>;
  return <Viewer value={value} theme={dark ? 'dark' : 'light'} />;
}
