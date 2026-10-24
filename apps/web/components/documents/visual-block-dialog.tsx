'use client';

/**
 * VisualBlockDialog — the popup where a person edits a data model, mockup or drawing that lives in a
 * document. Hosts the block's full editor (ER diagram + Prisma source, sandboxed HTML with device
 * sizes, Excalidraw canvas). Controlled, like MermaidEditorDialog: the opener passes the block's fence
 * body and an `onSave(source)`; nothing touches the document until Save.
 */

import { useEffect, useState } from 'react';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { getBlock } from '@/lib/editors/registry';
import type { BlockKind, ContentByKind } from '@/lib/editors/types';
import { useIsDark } from './mermaid-diagram';

export interface VisualBlockDialogState {
  kind: BlockKind;
  /** Fence body to open with. */
  initialSource: string;
  /** Commit the edited fence body back to the document. */
  onSave: (source: string) => void;
}

export function VisualBlockDialog({ state, onClose }: { state: VisualBlockDialogState | null; onClose: () => void }) {
  const open = state != null;
  const dark = useIsDark();
  // Keep the last session so the header doesn't flip during the close fade-out.
  const [shown, setShown] = useState<VisualBlockDialogState | null>(null);
  const [value, setValue] = useState<ContentByKind[BlockKind] | null>(null);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (!state) return;
    setShown(state);
    setValue(getBlock(state.kind).fromSource(state.initialSource));
    setDirty(false);
  }, [state]);

  const session = state ?? shown;
  if (!session) return null;
  const def = getBlock(session.kind);
  const Editor = def.Editor as React.ComponentType<{
    value: unknown; onChange: (v: unknown) => void; readOnly: boolean; theme: 'light' | 'dark';
  }>;

  const save = () => {
    if (state && value) state.onSave((def.toSource as (v: unknown) => string)(value));
    onClose();
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="flex h-[88vh] max-w-[min(1200px,95vw)] flex-col gap-3">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2"><def.icon className="h-4 w-4" /> Edit {def.label.toLowerCase()}</DialogTitle>
          <DialogDescription>{def.hint}. Saved into this document when you press Save.</DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-auto">
          {value && (
            <Editor value={value} onChange={(v) => { setValue(v as ContentByKind[BlockKind]); setDirty(true); }}
              readOnly={false} theme={dark ? 'dark' : 'light'} />
          )}
        </div>
        <div className="flex shrink-0 items-center justify-end gap-2">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button onClick={save} disabled={!dirty}>Save</Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
