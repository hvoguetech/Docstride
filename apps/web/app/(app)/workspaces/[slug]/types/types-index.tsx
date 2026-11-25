'use client';

// TypesIndex — master–detail Types page. LEFT: every type SET the workspace has (settings-style
// sub-nav); the workspace's ACTIVE set is marked, and clicking a set selects it for viewing. RIGHT:
// the types IN the selected set (with a "Not in this set" group), each answering "what will this make
// me fill in?" — a compact pill teaser inline, and the FULL section tree on hover (like the document
// outline). Every prior option is kept: New type, Edit, star = default, duplicate, add/remove from a
// set, and activating a set (now an inline "Use this set" instead of a modal).

import { useMemo, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
  Plus, Star, Pencil, MoreHorizontal, ChevronDown, ChevronRight, Loader2, Layers, Check, LayoutTemplate,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
} from '@/components/ui/dropdown-menu';
import {
  Tooltip, TooltipTrigger, TooltipContent, TooltipProvider,
} from '@/components/ui/tooltip';
import { countSections, ruleLabel, Section, TemplateStructure, TypeSet } from './type-structure';
import { useTypes, useTypeSets, useTypeActions } from './use-type-sets';
import { NewTypeDialog } from './new-type-dialog';
import { RepoPrimaryButton, RepoTab, RepoSectionTitle } from '@/components/shell/repo-page';

// One line of the hover peek — the section title, an "optional" marker, and its check chips; recurses
// for nested sections so the whole structure is visible without leaving the page.
function PeekSection({ s, depth = 0 }: { s: Section; depth?: number }) {
  const optional = s.required === false;
  return (
    <>
      <div style={{ paddingLeft: depth * 12 }} className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
        <span className={cn('text-[12.5px]', optional ? 'text-muted-foreground' : 'font-medium text-foreground')}>
          {s.title}
        </span>
        {optional && <span className="text-[10.5px] text-muted-foreground">optional</span>}
        {(s.rules || []).map((r) => (
          <span key={r} className="rounded bg-accent px-1 py-0.5 text-[10px] font-medium text-accent-foreground">
            {ruleLabel(r).short}
          </span>
        ))}
      </div>
      {s.children?.map((c) => <PeekSection key={c.key || c.title} s={c} depth={depth + 1} />)}
    </>
  );
}

// Hover card content: the type's full section tree (what a New-Document author would open).
function SectionPeek({ t }: { t: TemplateStructure }) {
  const secs = t.sections || [];
  const { total, required } = countSections(secs);
  return (
    <div className="w-72 max-w-[80vw]">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="truncate text-[12px] font-bold text-foreground">{t.name}</span>
        <span className="shrink-0 text-[11px] text-muted-foreground">
          {total} {total === 1 ? 'section' : 'sections'} · {required} req
        </span>
      </div>
      {secs.length === 0 ? (
        <p className="text-[12.5px] text-muted-foreground">No sections yet.</p>
      ) : (
        <div className="flex max-h-[60vh] flex-col gap-1 overflow-y-auto">
          {secs.map((s) => <PeekSection key={s.key || s.title} s={s} />)}
        </div>
      )}
    </div>
  );
}

// The hover-triggered info block (name + Default badge + pill teaser) shared by both lists. Kept
// separate from the row's action buttons so the peek trigger never wraps an interactive control.
function TypeInfo({ t, isDefault }: { t: TemplateStructure; isDefault?: boolean }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div className="flex min-w-0 flex-1 cursor-default items-center gap-2 py-1">
          <span className="truncate text-[14px] font-semibold leading-snug text-foreground">{t.name}</span>
          {isDefault && (
            <span className="rounded bg-accent px-1.5 py-0.5 text-[10.5px] font-bold text-accent-foreground">Default</span>
          )}
        </div>
      </TooltipTrigger>
      <TooltipContent side="right" align="start" sideOffset={8}
        className="border bg-popover p-3 text-popover-foreground shadow-md">
        <SectionPeek t={t} />
      </TooltipContent>
    </Tooltip>
  );
}

export function TypesIndex() {
  const { slug } = useParams<{ slug: string }>();
  const router = useRouter();
  const { data: types, isLoading } = useTypes(slug);
  const { data: setsData } = useTypeSets(slug);
  const actions = useTypeActions(slug);

  const [newOpen, setNewOpen] = useState(false);
  const [showNotInSet, setShowNotInSet] = useState(false);
  const [activating, setActivating] = useState(false);
  // Which set the RIGHT panel is showing. Defaults to the active set; the user can browse any set.
  const [selectedSlug, setSelectedSlug] = useState<string | null>(null);

  const sets = setsData?.sets ?? [];
  const activeSet = sets.find((s) => s.is_active);
  const selectedSet: TypeSet | undefined =
    sets.find((s) => s.slug === selectedSlug) ?? activeSet ?? sets[0];

  const bySlug = useMemo(() => {
    const m = new Map<string, TemplateStructure>();
    for (const t of types || []) m.set(t.category_slug, t);
    return m;
  }, [types]);

  // In-set types (in the set's own order), then everything else — both relative to the SELECTED set.
  const inSet: TemplateStructure[] = useMemo(() => {
    if (!selectedSet) return [];
    return selectedSet.members.map((s) => bySlug.get(s)).filter(Boolean) as TemplateStructure[];
  }, [selectedSet, bySlug]);
  const notInSet: TemplateStructure[] = useMemo(() => {
    const members = new Set(selectedSet?.members || []);
    return (types || []).filter((t) => !members.has(t.category_slug));
  }, [types, selectedSet]);

  const edit = (t: TemplateStructure) => router.push(`/workspaces/${slug}/types/${t.category_slug}`);

  const activateSelected = async () => {
    if (!selectedSet || selectedSet.is_active || activating) return;
    setActivating(true);
    try { await actions.changeSet(selectedSet.slug); toast.success(`Now using the ${selectedSet.name} set`); actions.invalidate(); }
    catch (e: any) { toast.error(e?.message || 'Failed to change set'); }
    finally { setActivating(false); }
  };
  const makeDefault = async (t: TemplateStructure) => {
    if (!selectedSet) return;
    try { await actions.makeDefault(selectedSet.slug, t.category_slug); toast.success(`“${t.name}” is now preselected in New Document`); actions.invalidate(); }
    catch (e: any) { toast.error(e?.message || 'Failed to set default'); }
  };
  const removeFromSet = async (t: TemplateStructure) => {
    if (!selectedSet) return;
    try { await actions.removeMember(selectedSet.slug, t.category_slug); toast.success(`Removed “${t.name}” from ${selectedSet.name}`); actions.invalidate(); }
    catch (e: any) { toast.error(e?.message || 'Failed to remove from set'); }
  };
  const addToSet = async (t: TemplateStructure) => {
    if (!selectedSet) return;
    try { await actions.addMember(selectedSet.slug, t.category_slug); toast.success(`Added “${t.name}” to ${selectedSet.name}`); actions.invalidate(); }
    catch (e: any) { toast.error(e?.message || 'Failed to add to set'); }
  };
  const duplicate = async (t: TemplateStructure) => {
    try {
      const created = await actions.createType({
        name: `${t.name} copy`, default_context_type: t.context_type || 'durable_knowledge',
        body_md: t.body_md || '',
      });
      toast.success(`Duplicated “${t.name}”`); actions.invalidate();
      router.push(`/workspaces/${slug}/types/${created.category_slug}`);
    } catch (e: any) { toast.error(e?.message || 'Failed to duplicate'); }
  };

  // Small actions in the rows, in the Issues style.
  const rowBtn = 'inline-flex h-7 items-center gap-1 rounded-md border border-border bg-card px-2.5 text-[12.5px] font-medium text-foreground/80 outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring';
  const sectionsLabel = (t: TemplateStructure) => {
    const { total, required } = countSections(t.sections);
    return `${total} ${total === 1 ? 'section' : 'sections'} · ${required} required`;
  };

  return (
    <TooltipProvider delayDuration={150}>
      {/* Edge to edge, like Issues: the headline, the sets as tabs (with the set's actions on the
          right), then the selected set's types. */}
      <div className="flex min-h-full flex-col bg-card">
        <header className="flex h-[52px] shrink-0 items-center gap-3 border-b border-border px-4">
          <h1 className="flex shrink-0 items-center gap-2 text-[18px] font-bold leading-none tracking-tight">
            <LayoutTemplate aria-hidden className="h-[18px] w-[18px] text-primary" />
            Types
          </h1>
        </header>

        {/* Type sets as tabs; the active set has a green dot. Right: use this set · New type. */}
        <div role="group" aria-label="Type sets" className="flex h-[42px] shrink-0 items-stretch gap-0.5 border-b border-border px-3">
          <div className="flex min-w-0 items-stretch gap-0.5 overflow-x-auto">
            {sets.length === 0 ? (
              <span className="flex items-center gap-2 px-2.5 text-[12.5px] text-muted-foreground">
                {isLoading ? <><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…</> : 'No sets yet'}
              </span>
            ) : (
              sets.map((set) => (
                <span key={set.slug} className="relative flex items-stretch" title={set.is_active ? `${set.name} (active set)` : set.name}>
                  <RepoTab
                    active={set.slug === selectedSet?.slug}
                    onClick={() => setSelectedSlug(set.slug)}
                    icon={Layers}
                    label={set.name}
                    count={set.count}
                  />
                  {set.is_active && (
                    <span aria-label="Active set" className="pointer-events-none absolute right-1 top-2 h-1.5 w-1.5 rounded-full bg-success" />
                  )}
                </span>
              ))
            )}
          </div>
          <div className="ml-auto flex shrink-0 items-center gap-2.5 pl-3 pr-1">
            {selectedSet && (selectedSet.is_active ? (
              <span className="inline-flex h-6 items-center gap-1 rounded-full bg-success/10 px-2 text-[11.5px] font-semibold text-success">
                <Check aria-hidden className="h-3 w-3" /> Active set
              </span>
            ) : (
              <button type="button" onClick={activateSelected} disabled={activating} className={rowBtn}>
                {activating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                Use this set
              </button>
            ))}
            <RepoPrimaryButton onClick={() => setNewOpen(true)}>New type</RepoPrimaryButton>
          </div>
        </div>

        <div className="flex-1 px-4 pb-6 pt-3">
          <p className="mb-3 text-[12.5px] text-muted-foreground">
            The sections a document starts with. One set is active at a time.
            {selectedSet && (
              <> <span className="text-foreground/70">{selectedSet.description
                || `${selectedSet.name}: ${selectedSet.count} ${selectedSet.count === 1 ? 'type' : 'types'} — every new document starts from one of these.`}</span></>
            )}
          </p>

          {!selectedSet ? (
            <div className="flex items-center justify-center rounded-xl border border-border py-16 text-sm text-muted-foreground">
              {isLoading ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading types…</> : 'Select a set'}
            </div>
          ) : (
            <div className="flex flex-col gap-6">
              {/* In the selected set */}
              <div>
                <RepoSectionTitle aside={<span className="inline-flex items-center gap-1 text-[12px] text-muted-foreground"><Star aria-hidden className="h-3 w-3" /> Starred type is preselected in New Document</span>}>
                  Types in this set
                </RepoSectionTitle>
                <div className="overflow-hidden rounded-xl border border-border">
                  {inSet.length === 0 ? (
                    <p className="px-4 py-6 text-center text-[13px] text-muted-foreground">
                      This set has no types yet. Add one from “Not in this set” below.
                    </p>
                  ) : (
                    inSet.map((t) => {
                      const isDefault = selectedSet.default_slug === t.category_slug;
                      return (
                        <div key={t.category_slug} className="group flex items-center gap-3.5 border-t border-border/70 px-3 py-2 transition-colors first:border-t-0 hover:bg-primary/[0.04]">
                          <button type="button" title={isDefault ? 'Preselected in New Document' : 'Make preselected'}
                                  aria-label={isDefault ? 'Preselected in New Document' : `Make ${t.name} preselected`}
                                  onClick={() => makeDefault(t)}
                                  className={cn('rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring', isDefault ? 'text-primary' : 'text-muted-foreground/30 hover:text-muted-foreground')}>
                            <Star className={cn('h-4 w-4', isDefault && 'fill-current')} />
                          </button>
                          <TypeInfo t={t} isDefault={isDefault} />
                          <span className="hidden shrink-0 text-[12.5px] text-muted-foreground sm:block">{sectionsLabel(t)}</span>
                          <div className="flex shrink-0 items-center gap-1">
                            <button type="button" onClick={() => edit(t)} className={rowBtn}>
                              <Pencil aria-hidden className="h-3.5 w-3.5" /> Edit
                            </button>
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <button type="button" aria-label={`More actions for ${t.name}`}
                                        className="grid h-7 w-7 place-items-center rounded-md text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted">
                                  <MoreHorizontal className="h-4 w-4" />
                                </button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end" className="w-48">
                                {!isDefault && <DropdownMenuItem onClick={() => makeDefault(t)}><Star className="mr-2 h-4 w-4" /> Make default</DropdownMenuItem>}
                                <DropdownMenuItem onClick={() => duplicate(t)}><Plus className="mr-2 h-4 w-4" /> Duplicate</DropdownMenuItem>
                                <DropdownMenuItem onClick={() => removeFromSet(t)}>Remove from set</DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Not in this set */}
              <div>
                <button type="button" onClick={() => setShowNotInSet((v) => !v)} aria-expanded={showNotInSet}
                        className="mb-2 flex w-full items-center gap-1.5 rounded-sm px-1 text-left text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                  {showNotInSet ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
                  Not in this set · {notInSet.length}
                  <span className="ml-auto text-[12px] font-normal normal-case tracking-normal">Available to specs, hidden from New Document</span>
                </button>
                {showNotInSet && (
                  <div className="overflow-hidden rounded-xl border border-border">
                    {notInSet.length === 0 ? (
                      <p className="px-4 py-4 text-center text-[13px] text-muted-foreground">Every type is in this set.</p>
                    ) : (
                      notInSet.map((t) => (
                        <div key={t.category_slug} className="group flex items-center gap-3.5 border-t border-border/70 px-3 py-2 transition-colors first:border-t-0 hover:bg-primary/[0.04]">
                          <span aria-hidden className="w-4 shrink-0" />
                          <TypeInfo t={t} />
                          <span className="hidden shrink-0 text-[12.5px] text-muted-foreground sm:block">{sectionsLabel(t)}</span>
                          <div className="flex shrink-0 items-center gap-1">
                            <button type="button" onClick={() => addToSet(t)} className={rowBtn}>
                              <Plus aria-hidden className="h-3.5 w-3.5" /> Add to set
                            </button>
                            <button type="button" onClick={() => edit(t)} className={rowBtn}>
                              <Pencil aria-hidden className="h-3.5 w-3.5" /> Edit
                            </button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </div>

      <NewTypeDialog
        slug={slug} open={newOpen} onOpenChange={setNewOpen}
        sets={sets} activeSlug={activeSet?.slug ?? null}
        existingTypes={types ?? []}
      />
    </TooltipProvider>
  );
}
