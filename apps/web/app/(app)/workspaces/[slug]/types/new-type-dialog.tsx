'use client';

// NewTypeDialog — creating a type asks only two things: a name, and what to start from (artboard 4).
// Sections are built in the full-page editor, where there's room to see them — so this dialog ends
// with "Create & add sections", which drops the author straight into the editor. The retrieval
// bucket deliberately left this dialog: it defaults to durable knowledge and is changed later, in
// words, from the editor footer.

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import { Loader2, FileText, Copy } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { serializeStructure, TemplateStructure, TypeSet } from './type-structure';
import { useTypeActions } from './use-type-sets';

export function NewTypeDialog({
  slug, open, onOpenChange, sets, activeSlug, existingTypes,
}: {
  slug: string;
  open: boolean;
  onOpenChange: (o: boolean) => void;
  sets: TypeSet[];
  activeSlug: string | null;
  existingTypes: TemplateStructure[];
}) {
  const router = useRouter();
  const actions = useTypeActions(slug);
  const [name, setName] = useState('');
  const [startFrom, setStartFrom] = useState<'empty' | 'copy'>('empty');
  const [copyFrom, setCopyFrom] = useState<string>('');
  const [chosenSets, setChosenSets] = useState<Set<string>>(new Set());
  const [creating, setCreating] = useState(false);

  // Initialize each time the dialog opens: blank name, empty start, active set preselected.
  const [wasOpen, setWasOpen] = useState(false);
  if (open && !wasOpen) {
    setWasOpen(true);
    setName(''); setStartFrom('empty'); setCopyFrom('');
    setChosenSets(new Set(activeSlug ? [activeSlug] : []));
  }
  if (!open && wasOpen) setWasOpen(false);

  const toggleSet = (s: string) => setChosenSets((prev) => {
    const next = new Set(prev); next.has(s) ? next.delete(s) : next.add(s); return next;
  });

  const create = async () => {
    if (!name.trim()) return;
    setCreating(true);
    try {
      let bodyMd = '';
      if (startFrom === 'copy' && copyFrom) {
        const src = existingTypes.find((t) => t.category_slug === copyFrom);
        if (src) bodyMd = src.body_md?.trim() ? src.body_md : serializeStructure(src.sections || []);
      }
      const created = await actions.createType({
        name: name.trim(), default_context_type: 'durable_knowledge', body_md: bodyMd,
      });
      // Add to each chosen set (best-effort; a failed membership shouldn't lose the created type).
      for (const setSlug of chosenSets) {
        await actions.addMember(setSlug, created.category_slug).catch(() => {});
      }
      actions.invalidate();
      toast.success(`Created “${created.name}” — now add its sections`);
      onOpenChange(false);
      router.push(`/workspaces/${slug}/types/${created.category_slug}`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create type');
    } finally {
      setCreating(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>New type</DialogTitle>
          <DialogDescription>Name it, pick a starting point. You’ll set the sections next.</DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4 py-1">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="nt-name">Name</Label>
            <input
              id="nt-name" value={name} autoFocus
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Security Review"
              className="w-full rounded-md border bg-background px-3 py-2 text-[14px]"
            />
          </div>

          <div className="flex flex-col gap-2">
            <Label>Start from</Label>
            <button type="button" onClick={() => setStartFrom('empty')}
              className={`flex items-center gap-3 rounded-lg border p-2.5 text-left ${startFrom === 'empty' ? 'border-primary bg-accent/40 ring-1 ring-primary' : 'hover:bg-muted/40'}`}>
              <FileText className="h-4 w-4 text-muted-foreground" />
              <div className="flex flex-col">
                <span className="text-[13.5px] font-semibold text-foreground">An empty structure</span>
                <span className="text-[12px] text-muted-foreground">Add your own sections</span>
              </div>
            </button>
            <button type="button" onClick={() => setStartFrom('copy')}
              className={`flex items-center gap-3 rounded-lg border p-2.5 text-left ${startFrom === 'copy' ? 'border-primary bg-accent/40 ring-1 ring-primary' : 'hover:bg-muted/40'}`}>
              <Copy className="h-4 w-4 text-muted-foreground" />
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="text-[13.5px] font-semibold text-foreground">A copy of an existing type</span>
                <span className="truncate text-[12px] text-muted-foreground">
                  {existingTypes.slice(0, 3).map((t) => t.name).join(', ')}…
                </span>
              </div>
            </button>
            {startFrom === 'copy' && (
              <select value={copyFrom} onChange={(e) => setCopyFrom(e.target.value)}
                      className="ml-7 rounded-md border bg-background px-2 py-1.5 text-[13.5px]">
                <option value="">Choose a type to copy…</option>
                {existingTypes.map((t) => <option key={t.category_slug} value={t.category_slug}>{t.name}</option>)}
              </select>
            )}
          </div>

          <div className="flex flex-col gap-2">
            <Label>Add to a set</Label>
            <div className="flex flex-wrap gap-1.5">
              {sets.map((s) => {
                const on = chosenSets.has(s.slug);
                return (
                  <button key={s.slug} type="button" onClick={() => toggleSet(s.slug)}
                    className={`rounded-full border px-2.5 py-1 text-[13px] font-medium ${on ? 'border-primary bg-primary text-primary-foreground' : 'text-foreground hover:bg-muted'}`}>
                    {s.name}{s.slug === activeSlug ? ' · active' : ''}
                  </button>
                );
              })}
            </div>
            <p className="text-[12px] text-muted-foreground">
              Pick any number of sets. It only appears in New Document for people whose active set includes it.
            </p>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={creating}>Cancel</Button>
          <Button onClick={create} disabled={creating || !name.trim() || (startFrom === 'copy' && !copyFrom)}>
            {creating ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            Create &amp; add sections
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
