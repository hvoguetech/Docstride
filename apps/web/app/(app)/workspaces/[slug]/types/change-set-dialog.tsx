'use client';

// ChangeSetDialog — replaces the "Active methodology" dropdown (artboard 2). A set is a choice you
// COMPARE, not a value you pick blind: each set shows its description, its default + sample types,
// and how many types it carries. Switching only changes which types appear in New Document;
// documents already written keep the sections they were created with.

import { useState } from 'react';
import { toast } from 'sonner';
import { Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { apiFetch } from '@/lib/use-api';
import { TypeSet } from './type-structure';

export function ChangeSetDialog({
  slug, open, onOpenChange, sets, activeSlug, nameFor, onChanged,
}: {
  slug: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  sets: TypeSet[];
  activeSlug: string;
  nameFor: (categorySlug: string) => string;
  onChanged: () => void;
}) {
  const [selected, setSelected] = useState(activeSlug);
  const [saving, setSaving] = useState(false);

  // Re-sync the selection to the active set each time the dialog opens.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) { setWasOpen(true); setSelected(activeSlug); }
  if (!open && wasOpen) setWasOpen(false);

  const apply = async () => {
    if (selected === activeSlug) { onOpenChange(false); return; }
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/workflow`, { method: 'PUT', body: JSON.stringify({ slug: selected }) });
      toast.success(`Now using the ${sets.find((s) => s.slug === selected)?.name ?? selected} set`);
      onChanged();
      onOpenChange(false);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to change set');
    } finally {
      setSaving(false);
    }
  };

  const selectedName = sets.find((s) => s.slug === selected)?.name ?? selected;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>Choose a type set</DialogTitle>
          <DialogDescription>
            The set decides which types your team sees in New Document. Documents already written keep
            the sections they were created with.
          </DialogDescription>
        </DialogHeader>

        <div className="grid grid-cols-1 gap-3 py-2 sm:grid-cols-3">
          {sets.map((set) => {
            const isSel = set.slug === selected;
            const ordered = [...set.members].sort(
              (a, b) => (b === set.default_slug ? 1 : 0) - (a === set.default_slug ? 1 : 0));
            const shown = ordered.slice(0, 3);
            const extra = ordered.length - shown.length;
            return (
              <button
                key={set.slug} type="button" onClick={() => setSelected(set.slug)}
                className={`flex flex-col gap-3 rounded-xl border p-3.5 text-left transition-colors ${
                  isSel ? 'border-primary bg-accent/40 ring-1 ring-primary' : 'hover:bg-muted/40'}`}
              >
                <div className="flex items-center gap-2">
                  <span className="flex-1 text-[16px] font-bold text-foreground">{set.name}</span>
                  <span className={`flex h-5 w-5 items-center justify-center rounded-full border ${
                    isSel ? 'border-primary bg-primary' : 'border-muted-foreground/40'}`}>
                    {isSel && <span className="h-2 w-2 rounded-full bg-primary-foreground" />}
                  </span>
                </div>
                <p className="min-h-[2.4rem] text-[13px] leading-snug text-muted-foreground">{set.description}</p>
                <div className="flex flex-col gap-1 text-[12.5px] text-muted-foreground">
                  {shown.map((s) => (
                    <span key={s} className={s === set.default_slug ? 'font-medium text-foreground' : ''}>
                      {nameFor(s)}{s === set.default_slug ? ' · default' : ''}
                    </span>
                  ))}
                  {extra > 0 && <span>+{extra} more</span>}
                </div>
                <span className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  {set.slug === activeSlug ? 'Current' : `${set.count} ${set.count === 1 ? 'type' : 'types'}`}
                </span>
              </button>
            );
          })}
        </div>

        <DialogFooter className="items-center sm:justify-between">
          <span className="mr-auto hidden text-[12.5px] text-muted-foreground sm:block">
            You can mix: add any single type to the active set from the “Not in this set” list.
          </span>
          <div className="flex items-center gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={saving}>Cancel</Button>
            <Button onClick={apply} disabled={saving}>
              {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
              {selected === activeSlug ? 'Keep current set' : `Use ${selectedName}`}
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
