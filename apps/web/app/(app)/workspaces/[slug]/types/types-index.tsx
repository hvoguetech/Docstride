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
  Plus, Star, Pencil, MoreHorizontal, ChevronDown, ChevronRight, Loader2, Layers, Check,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
} from '@/components/ui/dropdown-menu';
import {
  Tooltip, TooltipTrigger, TooltipContent, TooltipProvider,
} from '@/components/ui/tooltip';
import { countSections, ruleLabel, Section, TemplateStructure, TypeSet } from './type-structure';
import { useTypes, useTypeSets, useTypeActions } from './use-type-sets';
import { NewTypeDialog } from './new-type-dialog';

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
          <span className="truncate text-[15px] font-bold text-foreground">{t.name}</span>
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

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex h-full overflow-hidden bg-background">
        {/* LEFT — the set switcher (settings-style sub-nav) */}
        <aside className="flex w-[244px] shrink-0 flex-col border-r border-border bg-card">
          <div className="shrink-0 px-4 pb-2 pt-4">
            <h1 className="text-[19px] font-extrabold tracking-tight text-foreground">Types</h1>
            <p className="mt-0.5 text-[12px] leading-snug text-muted-foreground">
              The sections a document starts with. One set is active at a time.
            </p>
          </div>
          <div className="ctx-label px-4 pb-1 pt-2">Type sets</div>
          <div className="flex-1 overflow-y-auto px-2.5 pb-3">
            {sets.length === 0 ? (
              <div className="flex items-center gap-2 px-2.5 py-3 text-[12.5px] text-muted-foreground">
                {isLoading ? <><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…</> : 'No sets yet'}
              </div>
            ) : (
              sets.map((set) => {
                const isSel = set.slug === selectedSet?.slug;
                return (
                  <button key={set.slug} onClick={() => setSelectedSlug(set.slug)}
                          className={cn('ctx-item', isSel && 'active')}
                          title={set.is_active ? `${set.name} (active set)` : set.name}>
                    <Layers className={cn('h-3.5 w-3.5 shrink-0', isSel ? 'text-primary' : 'text-muted-foreground')} />
                    <span className="flex-1 truncate">{set.name}</span>
                    {set.is_active && (
                      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-success" title="Active set" />
                    )}
                    <span className="shrink-0 text-[11px] tabular-nums text-muted-foreground">{set.count}</span>
                  </button>
                );
              })
            )}
          </div>
        </aside>

        {/* RIGHT — the selected set's types */}
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {!selectedSet ? (
            <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
              {isLoading ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading types…</> : 'Select a set'}
            </div>
          ) : (
            <>
              <header className="flex shrink-0 items-start gap-4 border-b border-border px-6 py-4">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <h2 className="truncate text-[20px] font-bold text-foreground">{selectedSet.name}</h2>
                    {selectedSet.is_active ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-success/10 px-2 py-0.5 text-[11px] font-bold text-success">
                        <Check className="h-3 w-3" /> Active
                      </span>
                    ) : (
                      <Button variant="outline" size="sm" onClick={activateSelected} disabled={activating}>
                        {activating ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : null}
                        Use this set
                      </Button>
                    )}
                  </div>
                  <p className="mt-0.5 line-clamp-2 text-[13px] text-muted-foreground">
                    {selectedSet.description
                      || `${selectedSet.count} ${selectedSet.count === 1 ? 'type' : 'types'} · every new document starts from one of these`}
                  </p>
                </div>
                <Button onClick={() => setNewOpen(true)} className="shrink-0">
                  <Plus className="mr-1.5 h-4 w-4" /> New type
                </Button>
              </header>

              <div className="flex-1 overflow-y-auto px-6 py-5">
                <div className="mx-auto flex max-w-4xl flex-col gap-5">
                  {/* In the selected set */}
                  <div className="overflow-hidden rounded-xl border bg-card shadow-sm">
                    <div className="flex items-center gap-2 border-b bg-muted/40 px-4 py-2.5">
                      <span className="text-[10.5px] font-medium uppercase tracking-wide text-muted-foreground">
                        Types in this set
                      </span>
                      <span className="ml-auto inline-flex items-center gap-1 text-[12.5px] text-muted-foreground">
                        <Star className="h-3 w-3" /> Starred type is preselected in New Document
                      </span>
                    </div>
                    {inSet.length === 0 ? (
                      <p className="px-4 py-6 text-center text-[13px] text-muted-foreground">
                        This set has no types yet. Add one from “Not in this set” below.
                      </p>
                    ) : (
                      inSet.map((t) => {
                        const { total, required } = countSections(t.sections);
                        const isDefault = selectedSet.default_slug === t.category_slug;
                        return (
                          <div key={t.category_slug} className="group flex items-center gap-4 border-b px-4 py-3 last:border-b-0 hover:bg-accent/20">
                            <button title={isDefault ? 'Preselected in New Document' : 'Make preselected'}
                                    onClick={() => makeDefault(t)}
                                    className={isDefault ? 'text-primary' : 'text-muted-foreground/30 hover:text-muted-foreground'}>
                              <Star className={`h-4 w-4 ${isDefault ? 'fill-current' : ''}`} />
                            </button>
                            <TypeInfo t={t} isDefault={isDefault} />
                            <span className="hidden shrink-0 text-[13px] text-muted-foreground sm:block">
                              {total} {total === 1 ? 'section' : 'sections'} · {required} required
                            </span>
                            <div className="flex shrink-0 items-center gap-1">
                              <Button variant="outline" size="sm" onClick={() => edit(t)}>
                                <Pencil className="mr-1 h-3.5 w-3.5" /> Edit
                              </Button>
                              <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                  <button className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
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

                  {/* Not in this set */}
                  <div className="overflow-hidden rounded-xl border bg-card shadow-sm">
                    <button onClick={() => setShowNotInSet((v) => !v)}
                            className="flex w-full items-center gap-2 px-4 py-3 text-left hover:bg-muted/30">
                      {showNotInSet ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
                      <span className="text-[13.5px] font-semibold text-foreground">Not in this set · {notInSet.length} {notInSet.length === 1 ? 'type' : 'types'}</span>
                      <span className="ml-auto text-[12.5px] text-muted-foreground">Available to specs, hidden from New Document</span>
                    </button>
                    {showNotInSet && (
                      notInSet.length === 0 ? (
                        <p className="border-t px-4 py-4 text-center text-[13px] text-muted-foreground">Every type is in this set.</p>
                      ) : (
                        notInSet.map((t) => (
                          <div key={t.category_slug} className="group flex items-center gap-4 border-t px-4 py-3 hover:bg-accent/20">
                            <TypeInfo t={t} />
                            <span className="hidden shrink-0 text-[13px] text-muted-foreground sm:block">
                              {(() => { const c = countSections(t.sections); return `${c.total} ${c.total === 1 ? 'section' : 'sections'} · ${c.required} required`; })()}
                            </span>
                            <div className="flex shrink-0 items-center gap-1">
                              <Button variant="ghost" size="sm" onClick={() => addToSet(t)}>
                                <Plus className="mr-1 h-3.5 w-3.5" /> Add to set
                              </Button>
                              <Button variant="outline" size="sm" onClick={() => edit(t)}>
                                <Pencil className="mr-1 h-3.5 w-3.5" /> Edit
                              </Button>
                            </div>
                          </div>
                        ))
                      )
                    )}
                  </div>
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      <NewTypeDialog
        slug={slug} open={newOpen} onOpenChange={setNewOpen}
        sets={sets} activeSlug={activeSet?.slug ?? null}
        existingTypes={types ?? []}
      />
    </TooltipProvider>
  );
}
