'use client';

// NewDocumentDialog — the payoff of the Types redesign (artboard 4, right). The type list and the
// section preview are the SAME two columns as the Types index, so the Types page teaches this
// dialog. Pick a type (the set's starred default is preselected); the "Starts with" column shows
// exactly the sections the document will open with. No title field — the doc is created "Untitled"
// and named in the editor, matching the type editor's own live preview.

import { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { Loader2, Star } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { apiFetch } from '@/lib/use-api';
import { TemplateStructure } from './type-structure';
import { useTypes, useTypeSets } from './use-type-sets';

export function NewDocumentDialog({
  slug, open, onOpenChange, contextName, folderId, onCreated, initialType,
}: {
  slug: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  contextName: string;              // workspace name, for the subtitle
  folderId?: string | null;
  onCreated: (docId: string) => void;
  /** Preselect this type (category slug) when the dialog opens, instead of the set's default. */
  initialType?: string | null;
}) {
  const { data: types } = useTypes(slug);
  const { data: setsData } = useTypeSets(slug);
  const activeSet = setsData?.sets.find((s) => s.is_active);

  const bySlug = useMemo(() => {
    const m = new Map<string, TemplateStructure>();
    for (const t of types || []) m.set(t.category_slug, t);
    return m;
  }, [types]);

  const inSet: TemplateStructure[] = useMemo(() => {
    if (!activeSet) return [];
    return activeSet.members.map((s) => bySlug.get(s)).filter(Boolean) as TemplateStructure[];
  }, [activeSet, bySlug]);

  const [showAll, setShowAll] = useState(false);
  const [selected, setSelected] = useState<string>('');
  const [creating, setCreating] = useState(false);

  // Preselect the set's starred default each time the dialog opens.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setWasOpen(true);
    setShowAll(false);
    setSelected((initialType && bySlug.has(initialType) ? initialType : '') || activeSet?.default_slug || inSet[0]?.category_slug || (types || [])[0]?.category_slug || '');
  }
  if (!open && wasOpen) setWasOpen(false);

  const listed = showAll ? (types || []) : inSet;
  const selectedType = bySlug.get(selected);
  const topRequired = (selectedType?.sections || []).filter((s) => s.required !== false).length;

  const create = async () => {
    if (!selectedType) return;
    setCreating(true);
    try {
      const body: Record<string, unknown> = {
        title: `Untitled ${selectedType.name.toLowerCase()}`,
        category: selectedType.category_slug,
      };
      if (folderId) body.folder_id = folderId;
      const doc = await apiFetch<{ id: string }>(`/workspaces/${slug}/documents`, {
        method: 'POST', body: JSON.stringify(body),
      });
      toast.success('Document created');
      onOpenChange(false);
      if (doc?.id) onCreated(doc.id);
    } catch (e: any) {
      toast.error(e?.message || 'Could not create the document');
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>New document</DialogTitle>
          <DialogDescription>
            {contextName}{activeSet ? ` · ${activeSet.name} set` : ''}
          </DialogDescription>
        </DialogHeader>

        <div className="grid grid-cols-1 gap-4 py-1 sm:grid-cols-[1.4fr_1fr]">
          {/* Type list */}
          <div className="flex flex-col gap-1">
            {listed.length === 0 ? (
              <p className="text-[13px] text-muted-foreground">No types available.</p>
            ) : listed.map((t) => {
              const isSel = t.category_slug === selected;
              const isDefault = activeSet?.default_slug === t.category_slug;
              return (
                <button key={t.category_slug} type="button" onClick={() => setSelected(t.category_slug)}
                  className={`flex items-center gap-2 rounded-lg px-3 py-2 text-left ${isSel ? 'bg-accent text-accent-foreground' : 'hover:bg-muted'}`}>
                  {isDefault && <Star className="h-3.5 w-3.5 shrink-0 fill-current text-primary" />}
                  <span className="flex-1 text-[14px] font-semibold text-foreground">{t.name}</span>
                  {isDefault && <span className="text-[10.5px] font-bold uppercase tracking-wide text-muted-foreground">Default</span>}
                </button>
              );
            })}
            {!showAll && (types?.length ?? 0) > inSet.length && (
              <button type="button" onClick={() => setShowAll(true)}
                      className="mt-1 self-start px-3 text-[13px] text-muted-foreground hover:text-foreground">
                All {types?.length} types
              </button>
            )}
          </div>

          {/* Starts with */}
          <div className="flex flex-col gap-2 rounded-lg bg-muted/40 p-3">
            <span className="text-[10.5px] font-medium uppercase tracking-wide text-muted-foreground">Starts with</span>
            <div className="flex flex-col gap-1.5">
              {(selectedType?.sections || []).length === 0 ? (
                <span className="text-[13px] text-muted-foreground">No sections — a blank document.</span>
              ) : (selectedType!.sections).map((s, i) => (
                <span key={i} className={`text-[13.5px] ${s.required === false ? 'text-muted-foreground' : 'font-semibold text-foreground'}`}>
                  {s.title}{s.required === false ? ' · optional' : ''}
                </span>
              ))}
            </div>
          </div>
        </div>

        <DialogFooter className="items-center sm:justify-between">
          <span className="mr-auto text-[12.5px] text-muted-foreground">
            {topRequired > 0
              ? `${topRequired} ${topRequired === 1 ? 'section is' : 'sections are'} required before this document can go to review.`
              : 'This type has no required sections.'}
          </span>
          <div className="flex items-center gap-2">
            <Button variant="outline" onClick={() => onOpenChange(false)} disabled={creating}>Cancel</Button>
            <Button onClick={create} disabled={creating || !selectedType}>
              {creating ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
              Create document
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
