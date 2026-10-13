'use client';

/**
 * Read-only render of a typed artifact from its raw revision content_json. Used where editing isn't
 * available (repo-less workspace docs) and for compact thumbnails (Builder Design tab).
 */

import { useMemo } from 'react';
import { getEditor } from '@/lib/editors/registry';
import type { VisualKind } from '@/lib/editors/types';
import { useThemeMode } from '@/components/editors/use-theme-mode';

export function ArtifactViewer({ kind, contentJson, compact }: { kind: VisualKind; contentJson: unknown; compact?: boolean }) {
  const theme = useThemeMode();
  const def = getEditor(kind);
  const value = useMemo(() => def.fromJson(contentJson), [def, contentJson]);
  const Viewer = def.Viewer as React.ComponentType<{ value: unknown; theme: typeof theme; compact?: boolean }>;
  return <Viewer value={value} theme={theme} compact={compact} />;
}
