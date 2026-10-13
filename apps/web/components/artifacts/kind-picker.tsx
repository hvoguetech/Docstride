'use client';

/** Kind choice for the New Document dialogs: Document (markdown) or one of the visual kinds. */
import { FileText } from 'lucide-react';
import { listVisualEditors } from '@/lib/editors/registry';
import type { ArtifactKind } from '@/lib/editors/types';

export function KindPicker({ value, onChange }: { value: ArtifactKind; onChange: (k: ArtifactKind) => void }) {
  const options = [
    { kind: 'markdown' as ArtifactKind, label: 'Document', description: 'A spec or written document (rich text).', icon: FileText },
    ...listVisualEditors().map((d) => ({ kind: d.kind as ArtifactKind, label: d.label, description: d.description, icon: d.icon })),
  ];
  return (
    <div role="radiogroup" aria-label="Kind" className="grid grid-cols-2 gap-2 sm:grid-cols-3">
      {options.map((o) => {
        const Icon = o.icon;
        const active = value === o.kind;
        return (
          <button key={o.kind} type="button" role="radio" aria-checked={active} onClick={() => onChange(o.kind)}
            className={`flex flex-col items-start gap-1 rounded-md border p-2.5 text-left transition-colors ${active ? 'border-primary bg-primary/10' : 'hover:bg-muted/50'}`}>
            <span className="inline-flex items-center gap-1.5 text-sm font-medium"><Icon className="h-4 w-4" /> {o.label}</span>
            <span className="text-[11px] leading-snug text-muted-foreground">{o.description}</span>
          </button>
        );
      })}
    </div>
  );
}
