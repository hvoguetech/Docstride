'use client';

// TypeEditor — the full-page structure editor that replaces the cramped modal (Types redesign,
// artboard 3). Left: the sections of the type, each with a plain-word Required/Optional toggle,
// author guidance, and "checks before review" (the old <!-- rules --> as sentences). Right: a live
// document preview — the document an author actually opens for this type. One editor: the
// Form/Markdown tabs are gone; markdown import/export lives in the ⋯ menu.

import { useMemo, useState, useRef } from 'react';
import { useRouter } from 'next/navigation';
import { toast } from 'sonner';
import {
  ChevronLeft, MoreHorizontal, GripVertical, Plus, Trash2, ArrowUp, ArrowDown,
  ChevronRight as IndentIcon, ChevronLeft as OutdentIcon, Loader2, X, Star,
  Download, Upload, Copy, RotateCcw, Pencil,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { useDialogs } from '@/components/ui/prompt-dialog';
import {
  Section, parseStructure, serializeStructure, RULE_LIBRARY, ruleLabel, CONTEXT_TYPES,
} from './type-structure';
import { TypePreview } from './type-preview';
import { useTypes, useTypeSets, useTypeActions } from './use-type-sets';

// ── Immutable tree ops by path (array of child indices) ──────────────────────
function at(nodes: Section[], path: number[]): Section {
  let n: any = { children: nodes };
  for (const i of path) n = n.children[i];
  return n;
}
function siblingsOf(nodes: Section[], path: number[]): Section[] {
  return path.length <= 1 ? nodes : at(nodes, path.slice(0, -1)).children;
}
const clone = (nodes: Section[]): Section[] => JSON.parse(JSON.stringify(nodes));

// A type's starting structure: its own body if customized, else the effective sections rendered to
// markdown so the author edits real structure rather than a blank box.
function starterMarkdown(t: { body_md: string; sections: Section[] }): string {
  if (t.body_md?.trim()) return t.body_md;
  return serializeStructure(t.sections || []);
}

export function TypeEditor({ slug, categorySlug }: { slug: string; categorySlug: string }) {
  const router = useRouter();
  const { data: types, isLoading } = useTypes(slug);
  const { data: setsData } = useTypeSets(slug);
  const actions = useTypeActions(slug);
  const { confirm, prompt, node: dialogNode } = useDialogs();

  const type = useMemo(
    () => (types || []).find((t) => t.category_slug === categorySlug),
    [types, categorySlug],
  );

  const initialMd = useMemo(() => (type ? starterMarkdown(type) : ''), [type]);
  // Baseline for the dirty check is the STARTER round-tripped through parse→serialize, so it matches
  // exactly what `currentMd` produces from an untouched tree (raw body_md may differ in whitespace).
  const baselineMd = useMemo(() => serializeStructure(parseStructure(initialMd)), [initialMd]);
  const [tree, setTree] = useState<Section[] | null>(null);
  const [expanded, setExpanded] = useState<string>(''); // path key of the open section
  const [ctype, setCtype] = useState<string | undefined>(undefined);
  const [saving, setSaving] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [importMd, setImportMd] = useState('');
  const dragPath = useRef<number[] | null>(null);

  // Seed local state when the type loads, when navigating to a different type, OR when the loaded
  // body changes (a save/reset refetch). Keyed by slug + body so an in-place edit never re-seeds
  // (which would drop edits) but a genuine server change does.
  const seedKey = type ? `${type.category_slug}::${initialMd}` : null;
  const seededFrom = useRef<string | null>(null);
  if (type && seededFrom.current !== seedKey) {
    seededFrom.current = seedKey;
    setTree(parseStructure(initialMd));
    setCtype(type.context_type);
    setExpanded('');
  }

  if (isLoading || (!type && !types)) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Loading type…
      </div>
    );
  }
  if (!type) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 text-sm text-muted-foreground">
        <p>That document type doesn’t exist in this workspace.</p>
        <Button variant="outline" onClick={() => router.push(`/workspaces/${slug}/types`)}>
          <ChevronLeft className="mr-1 h-4 w-4" /> Back to Types
        </Button>
      </div>
    );
  }

  const t = tree ?? [];
  const commit = (next: Section[]) => setTree(next);
  const currentMd = serializeStructure(t);
  const dirty = currentMd !== baselineMd;
  const activeSet = setsData?.sets.find((s) => s.is_active);
  const isDefault = activeSet?.default_slug === type.category_slug;
  const canEditBucket = !!type.category_id; // built-ins have a fixed, code-defined bucket

  // ── mutations on the tree ──
  const setTitle = (p: number[], v: string) => { const n = clone(t); at(n, p).title = v; commit(n); };
  const setHint = (p: number[], v: string) => { const n = clone(t); at(n, p).hint = v; commit(n); };
  const toggleReq = (p: number[], required: boolean) => { const n = clone(t); at(n, p).required = required; commit(n); };
  const addSection = () => {
    const n = clone(t);
    n.push({ title: 'New section', required: true, rules: [], children: [] });
    commit(n);
    setExpanded(String(n.length - 1));
  };
  const addChild = (p: number[]) => {
    const n = clone(t); at(n, p).children.push({ title: 'New subsection', required: true, rules: [], children: [] });
    commit(n);
  };
  const del = (p: number[]) => { const n = clone(t); siblingsOf(n, p).splice(p[p.length - 1], 1); commit(n); };
  const move = (p: number[], dir: -1 | 1) => {
    const n = clone(t); const sib = siblingsOf(n, p); const i = p[p.length - 1]; const j = i + dir;
    if (j < 0 || j >= sib.length) return; [sib[i], sib[j]] = [sib[j], sib[i]]; commit(n);
  };
  const indent = (p: number[]) => {
    const i = p[p.length - 1]; if (i === 0) return;
    const n = clone(t); const sib = siblingsOf(n, p); const [node] = sib.splice(i, 1); sib[i - 1].children.push(node); commit(n);
  };
  const outdent = (p: number[]) => {
    if (p.length < 2) return;
    const n = clone(t); const node = at(n, p);
    at(n, p.slice(0, -1)).children.splice(p[p.length - 1], 1);
    siblingsOf(n, p.slice(0, -1)).splice(p[p.length - 2] + 1, 0, node); commit(n);
  };
  const addRule = async (p: number[], rule: string) => {
    let r = rule;
    if (rule === 'min_items') {
      const val = await prompt({ title: 'At least how many items?', label: 'Minimum items', defaultValue: '2', confirmText: 'Add check' });
      if (!val) return; r = `min_items:${parseInt(val, 10) || 1}`;
    }
    const n = clone(t); const node = at(n, p); if (!node.rules.includes(r)) node.rules.push(r); commit(n);
  };
  const removeRule = (p: number[], rule: string) => {
    const n = clone(t); const node = at(n, p); node.rules = node.rules.filter((x) => x !== rule); commit(n);
  };
  // Drag reorder among same-parent siblings (nesting stays a menu action).
  const onDrop = (target: number[]) => {
    const from = dragPath.current; dragPath.current = null;
    if (!from || from.join('.') === target.join('.')) return;
    if (from.slice(0, -1).join('.') !== target.slice(0, -1).join('.')) return; // same parent only
    const n = clone(t); const sib = siblingsOf(n, from);
    const [node] = sib.splice(from[from.length - 1], 1);
    sib.splice(target[target.length - 1], 0, node); commit(n);
  };

  const save = async () => {
    setSaving(true);
    try {
      await actions.saveStructure(type.category_slug, currentMd);
      toast.success(`Saved “${type.name}”`);
      actions.invalidate(); // refetch → initialMd changes → seed re-syncs, dirty clears
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save type');
    } finally {
      setSaving(false);
    }
  };
  const discard = () => { setTree(parseStructure(initialMd)); setExpanded(''); };

  const changeBucket = async (v: string) => {
    if (!type.category_id) return;
    setCtype(v);
    try {
      await actions.changeBucket(type.category_id, v);
      toast.success('Retrieval bucket updated');
      actions.invalidate();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to update bucket');
      setCtype(type.context_type);
    }
  };

  const duplicate = async () => {
    try {
      const created = await actions.createType({
        name: `${type.name} copy`,
        default_context_type: type.context_type || 'durable_knowledge',
        body_md: currentMd,
      });
      toast.success(`Duplicated as “${type.name} copy”`);
      actions.invalidate();
      router.push(`/workspaces/${slug}/types/${created.category_slug}`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to duplicate');
    }
  };
  const resetToDefault = async () => {
    const ok = await confirm({
      title: `Reset “${type.name}” to the platform default?`,
      description: 'Your customized structure for this type is discarded. Existing documents keep their content.',
      confirmText: 'Reset', destructive: true,
    });
    if (!ok) return;
    try { await actions.resetType(type.category_slug); toast.success(`Reverted “${type.name}” to default`); actions.invalidate(); }
    catch (e: any) { toast.error(e?.message || 'Failed to reset'); }
  };
  const deleteType = async () => {
    if (!type.category_id) return;
    const ok = await confirm({
      title: `Delete “${type.name}”?`,
      description: 'This document type is removed. Existing documents keep their content.',
      confirmText: 'Delete type', destructive: true,
    });
    if (!ok) return;
    try {
      if (type.is_override) await actions.resetType(type.category_slug).catch(() => {});
      await actions.deleteCategory(type.category_id);
      toast.success(`Deleted “${type.name}”`);
      actions.invalidate();
      router.push(`/workspaces/${slug}/types`);
    } catch (e: any) { toast.error(e?.message || 'Failed to delete type'); }
  };
  const rename = async () => {
    if (!type.category_id) return;
    const name = await prompt({ title: 'Rename type', label: 'Name', defaultValue: type.name, confirmText: 'Rename' });
    if (!name || name === type.name) return;
    try {
      await actions.renameCategory(type.category_id, name);
      toast.success('Renamed'); actions.invalidate();
    } catch (e: any) { toast.error(e?.message || 'Failed to rename'); }
  };
  const exportMd = async () => {
    try { await navigator.clipboard.writeText(currentMd); toast.success('Markdown copied to clipboard'); }
    catch { setImportMd(currentMd); setImportOpen(true); }
  };
  const applyImport = () => { setTree(parseStructure(importMd)); setImportOpen(false); toast.message('Imported — review, then Save type'); };

  return (
    <div className="flex h-full flex-col bg-background">
      {/* Top bar */}
      <div className="flex items-center gap-3 border-b bg-card px-5 py-3">
        <button onClick={() => router.push(`/workspaces/${slug}/types`)}
                className="flex items-center gap-1 text-[13.5px] font-semibold text-muted-foreground hover:text-foreground">
          <ChevronLeft className="h-4 w-4" /> Types
        </button>
        <div className="h-5 w-px bg-border" />
        <span className="text-[15.5px] font-bold text-foreground">{type.name}</span>
        {isDefault && (
          <span className="inline-flex items-center gap-1 rounded bg-accent px-1.5 py-0.5 text-[11px] font-bold text-accent-foreground">
            <Star className="h-3 w-3 fill-current" /> Default
          </span>
        )}
        <span className="ml-auto text-[12.5px] text-muted-foreground">
          {type.is_builtin ? 'Built-in' : 'Custom'}{type.is_override ? ' · customized' : ''}
        </span>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
              <MoreHorizontal className="h-5 w-5" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-52">
            <DropdownMenuItem onClick={exportMd}><Download className="mr-2 h-4 w-4" /> Export markdown</DropdownMenuItem>
            <DropdownMenuItem onClick={() => { setImportMd(currentMd); setImportOpen(true); }}>
              <Upload className="mr-2 h-4 w-4" /> Import markdown…
            </DropdownMenuItem>
            <DropdownMenuItem onClick={duplicate}><Copy className="mr-2 h-4 w-4" /> Duplicate type</DropdownMenuItem>
            {type.category_id && (
              <DropdownMenuItem onClick={rename}><Pencil className="mr-2 h-4 w-4" /> Rename…</DropdownMenuItem>
            )}
            {type.is_override && (
              <DropdownMenuItem onClick={resetToDefault}><RotateCcw className="mr-2 h-4 w-4" /> Reset to default</DropdownMenuItem>
            )}
            {type.category_id && (
              <>
                <DropdownMenuSeparator />
                <DropdownMenuItem onClick={deleteType} className="text-destructive focus:text-destructive">
                  <Trash2 className="mr-2 h-4 w-4" /> Delete type
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {/* Body: sections | preview */}
      <div className="flex min-h-0 flex-1">
        <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
          <div>
            <h2 className="text-[19px] font-extrabold text-foreground">Sections</h2>
            <p className="text-[13.5px] text-muted-foreground">
              Drag to reorder. Documents of this type open with exactly these headings, in this order.
            </p>
          </div>
          <div className="flex flex-col gap-2">
            {t.length === 0 ? (
              <p className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
                No sections yet. Add the first one below.
              </p>
            ) : (
              t.map((s, i) => (
                <SectionRow
                  key={s.key || `${i}-${s.title}`} node={s} path={[i]} depth={0}
                  expanded={expanded} setExpanded={setExpanded}
                  setTitle={setTitle} setHint={setHint} toggleReq={toggleReq}
                  addChild={addChild} del={del} move={move} indent={indent} outdent={outdent}
                  addRule={addRule} removeRule={removeRule}
                  dragPath={dragPath} onDrop={onDrop}
                />
              ))
            )}
            <button onClick={addSection}
                    className="flex items-center gap-2 self-start rounded-lg border px-3 py-2 text-[13.5px] font-bold text-foreground hover:bg-muted">
              <Plus className="h-4 w-4" /> Add section
            </button>
          </div>
        </div>

        <div className="hidden w-[42%] min-w-0 flex-col gap-3 border-l bg-muted/30 p-5 lg:flex">
          <div className="flex items-center gap-2">
            <span className="text-[10.5px] font-medium uppercase tracking-wide text-muted-foreground">What the author sees</span>
            <span className="ml-auto inline-flex items-center gap-1 text-[12.5px] text-muted-foreground">
              <span className="h-1.5 w-1.5 rounded-full bg-success" /> Live
            </span>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            <TypePreview
              name={`Untitled ${type.name.toLowerCase()}`}
              subtitle={type.name}
              sections={t}
              contextType={ctype}
            />
          </div>
          {canEditBucket && (
            <div className="flex items-center gap-2 text-[12.5px] text-muted-foreground">
              <span>Retrieval bucket</span>
              <select value={ctype} onChange={(e) => changeBucket(e.target.value)}
                      className="rounded border bg-background px-2 py-1 text-[12.5px]">
                {CONTEXT_TYPES.map((c) => <option key={c.v} value={c.v}>{c.noun}</option>)}
              </select>
            </div>
          )}
        </div>
      </div>

      {/* Bottom action bar */}
      <div className="flex items-center gap-3 border-t bg-card px-5 py-3">
        <span className="flex items-center gap-2 text-[13px] text-muted-foreground">
          {dirty && <span className="h-1.5 w-1.5 rounded-full bg-primary" />}
          {dirty ? 'Unsaved changes · existing documents are not rewritten' : 'All changes saved'}
        </span>
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" onClick={discard} disabled={!dirty || saving}>Discard</Button>
          <Button onClick={save} disabled={!dirty || saving}>
            {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null} Save type
          </Button>
        </div>
      </div>

      {/* Import markdown dialog */}
      <Dialog open={importOpen} onOpenChange={setImportOpen}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Import structure from markdown</DialogTitle>
            <DialogDescription>
              Paste a template body. <code>##</code> = section, <code>###</code> = subsection; a{' '}
              <code>&lt;!-- optional, ac, min_items:2 --&gt;</code> comment sets checks. Replaces the
              current structure — review before saving.
            </DialogDescription>
          </DialogHeader>
          <textarea rows={14} value={importMd} onChange={(e) => setImportMd(e.target.value)}
                    className="w-full rounded-md border bg-background p-2 font-mono text-xs" />
          <DialogFooter>
            <Button variant="outline" onClick={() => setImportOpen(false)}>Cancel</Button>
            <Button onClick={applyImport}>Load into editor</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
      {dialogNode}
    </div>
  );
}

// ── Section row (recursive) ──────────────────────────────────────────────────
function SectionRow(props: {
  node: Section; path: number[]; depth: number;
  expanded: string; setExpanded: (k: string) => void;
  setTitle: (p: number[], v: string) => void;
  setHint: (p: number[], v: string) => void;
  toggleReq: (p: number[], required: boolean) => void;
  addChild: (p: number[]) => void; del: (p: number[]) => void;
  move: (p: number[], d: -1 | 1) => void; indent: (p: number[]) => void; outdent: (p: number[]) => void;
  addRule: (p: number[], rule: string) => void; removeRule: (p: number[], rule: string) => void;
  dragPath: React.MutableRefObject<number[] | null>; onDrop: (target: number[]) => void;
}) {
  const {
    node, path, depth, expanded, setExpanded, setTitle, setHint, toggleReq,
    addChild, del, move, indent, outdent, addRule, removeRule, dragPath, onDrop,
  } = props;
  const pk = path.join('.');
  const isOpen = expanded === pk;

  return (
    <div>
      <div
        draggable
        onDragStart={(e) => { dragPath.current = path; e.dataTransfer.effectAllowed = 'move'; }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => { e.preventDefault(); onDrop(path); }}
        style={{ marginLeft: depth * 18 }}
        className={`rounded-lg border bg-card ${isOpen ? 'shadow-sm' : ''}`}
      >
        <div className="flex items-center gap-2.5 px-3 py-2.5">
          <span className="cursor-grab text-muted-foreground/60 hover:text-muted-foreground" title="Drag to reorder">
            <GripVertical className="h-4 w-4" />
          </span>
          <button onClick={() => setExpanded(isOpen ? '' : pk)}
                  className="flex-1 text-left text-[14.5px] font-semibold text-foreground hover:text-primary">
            {node.title || 'Untitled'}
          </button>
          <RequiredToggle required={node.required !== false} onChange={(r) => toggleReq(path, r)} />
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
                <MoreHorizontal className="h-4 w-4" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-48">
              <DropdownMenuItem onClick={() => { setExpanded(pk); addChild(path); }}><Plus className="mr-2 h-4 w-4" /> Add subsection</DropdownMenuItem>
              <DropdownMenuItem onClick={() => move(path, -1)}><ArrowUp className="mr-2 h-4 w-4" /> Move up</DropdownMenuItem>
              <DropdownMenuItem onClick={() => move(path, 1)}><ArrowDown className="mr-2 h-4 w-4" /> Move down</DropdownMenuItem>
              <DropdownMenuItem onClick={() => indent(path)}><IndentIcon className="mr-2 h-4 w-4" /> Nest under previous</DropdownMenuItem>
              {path.length > 1 && (
                <DropdownMenuItem onClick={() => outdent(path)}><OutdentIcon className="mr-2 h-4 w-4" /> Un-nest</DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => del(path)} className="text-destructive focus:text-destructive">
                <Trash2 className="mr-2 h-4 w-4" /> Delete
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>

        {isOpen && (
          <div className="flex flex-col gap-3 border-t px-3 py-3">
            <div className="flex flex-col gap-1.5">
              <label className="text-[11.5px] font-bold uppercase tracking-wide text-muted-foreground">Heading</label>
              <input value={node.title} onChange={(e) => setTitle(path, e.target.value)}
                     className="w-full rounded-md border bg-background px-2 py-1.5 text-[13.5px]" />
            </div>
            <div className="flex flex-col gap-1.5">
              <label className="text-[11.5px] font-bold uppercase tracking-wide text-muted-foreground">Guidance for the author</label>
              <textarea rows={2} value={node.hint || ''} onChange={(e) => setHint(path, e.target.value)}
                        placeholder="One line the author sees under this heading."
                        className="w-full resize-none rounded-md border bg-muted/40 px-2 py-1.5 text-[13.5px]" />
            </div>
            <div className="flex flex-col gap-1.5">
              <label className="text-[11.5px] font-bold uppercase tracking-wide text-muted-foreground">Checks before review</label>
              <div className="flex flex-wrap items-center gap-2">
                {(node.rules || []).map((r) => (
                  <span key={r} className="inline-flex items-center gap-1 rounded-full border border-primary/30 bg-accent/60 px-2 py-0.5 text-[12px] text-accent-foreground">
                    {ruleLabel(r).full}
                    <button onClick={() => removeRule(path, r)} className="text-muted-foreground hover:text-foreground"><X className="h-3 w-3" /></button>
                  </span>
                ))}
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <button className="inline-flex items-center gap-1 rounded-full border border-dashed px-2 py-0.5 text-[12px] text-muted-foreground hover:text-foreground">
                      <Plus className="h-3 w-3" /> Add a check
                    </button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="start" className="w-56">
                    {RULE_LIBRARY.filter((r) => r.param || !(node.rules || []).includes(r.id)).map((r) => (
                      <DropdownMenuItem key={r.id} onClick={() => addRule(path, r.id)}>{r.full}</DropdownMenuItem>
                    ))}
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
            </div>
            <button onClick={() => addChild(path)}
                    className="flex items-center gap-2 self-start text-[13px] text-muted-foreground hover:text-foreground">
              <span className="rounded border px-1.5 py-0.5 text-[11px]"><Plus className="h-3 w-3" /></span>
              Add a subsection level under this heading
            </button>
          </div>
        )}
      </div>

      {node.children?.length > 0 && (
        <div className="mt-2 flex flex-col gap-2">
          {node.children.map((c, i) => (
            <SectionRow key={c.key || `${i}-${c.title}`} {...props} node={c} path={[...path, i]} depth={depth + 1} />
          ))}
        </div>
      )}
    </div>
  );
}

function RequiredToggle({ required, onChange }: { required: boolean; onChange: (r: boolean) => void }) {
  return (
    <div className="flex items-center rounded-md bg-muted p-0.5 text-[12px] font-semibold">
      <button onClick={() => onChange(true)}
              className={`rounded px-2 py-0.5 ${required ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'}`}>
        Required
      </button>
      <button onClick={() => onChange(false)}
              className={`rounded px-2 py-0.5 ${!required ? 'bg-card text-foreground shadow-sm' : 'text-muted-foreground'}`}>
        Optional
      </button>
    </div>
  );
}
