'use client';

// DocumentTypesManager — the document-types (a.k.a. "Types") management UI. Extracted from the old
// settings page so it can render as the top-level **Types** tab (/workspaces/[slug]/types) OUTSIDE
// the settings chrome, while the old /document-templates route redirects to it. Types are workspace-
// level templates (a name + retrieval bucket + required structure) that specs across any product are
// built on. Behavior is unchanged from the previous settings page.

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Label } from '@/components/ui/label';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog';
import { Pencil, RotateCcw, Loader2, Plus, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { StructureFormEditor } from './structure-form-editor';
import { SettingsHeader } from '@/components/settings/settings-header';

interface Section {
  key: string;
  title: string;
  hint?: string;
  required?: boolean;
  rules?: string[];
  children?: Section[];
  level?: number;
}

interface TemplateStructure {
  category_slug: string;
  name: string;
  description?: string;
  context_type?: string;
  is_builtin?: boolean;
  category_id?: string | null;
  body_md: string;
  sections: Section[];
  is_override: boolean;
  scope_used: string;
}

const CONTEXT_TYPES = [
  { v: 'durable_knowledge', l: 'Durable knowledge — specs, design, reference' },
  { v: 'decision', l: 'Decision record — append-only' },
  { v: 'working_state', l: 'Working state — tasks, notes' },
  { v: 'transcript', l: 'Transcript' },
];
const CTYPE_LABEL: Record<string, string> = {
  durable_knowledge: 'durable knowledge', decision: 'decision', working_state: 'working state', transcript: 'transcript',
};

interface WorkflowFull {
  slug: string;
  name: string;
  templates: Record<string, string>;
}
interface WorkflowInfo {
  active: string;
  name: string;
  available: { slug: string; name: string }[];
  workflows_full: WorkflowFull[];
}

// Prefill the editor: an overridden template uses its own body; otherwise derive a starting point
// from the default sections so the author edits real structure rather than a blank box.
function starterMarkdown(t: TemplateStructure): string {
  if (t.body_md?.trim()) return t.body_md;
  const render = (nodes: Section[], level = 2): string =>
    nodes
      .map((s) => {
        const ann = [s.required === false ? 'optional' : null, ...(s.rules || [])].filter(Boolean);
        const head = `${'#'.repeat(level)} ${s.title}${ann.length ? ` <!-- ${ann.join(', ')} -->` : ''}`;
        const body = s.hint ? `\n${s.hint}` : '';
        const kids = s.children && s.children.length ? '\n\n' + render(s.children, level + 1) : '';
        return `${head}${body}${kids}`;
      })
      .join('\n\n');
  return render(t.sections);
}

// Client-side mirror of the server's parse_template_md (services/document_template.py) so the
// editor shows a LIVE structure preview as you type. The server re-parses on save (authoritative);
// this is only a visual aid, so exact parity with the backend keeps the preview honest.
function parseTemplateMd(md: string): Section[] {
  const HEADING = /^\s{0,3}(#{2,6})\s+(.+?)\s*#*\s*$/;
  const slugify = (t: string) =>
    (t || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'section';
  const stripComments = (s: string) => s.replace(/<!--[\s\S]*?-->/g, '');
  const parseRules = (text: string) => {
    const toks: string[] = [];
    for (const m of text.matchAll(/<!--([\s\S]*?)-->/g)) {
      for (const part of m[1].trim().split(/[,\s]+/)) {
        const p = part.trim().toLowerCase();
        if (p) toks.push(p);
      }
    }
    return {
      optional: toks.includes('optional'),
      required: toks.includes('required'),
      rules: toks.filter((t) => t !== 'optional' && t !== 'required'),
    };
  };

  const root: Section[] = [];
  const stack: { level: number; node: Section }[] = [];
  let cur: Section | null = null;
  for (const line of (md || '').split('\n')) {
    const hm = line.match(HEADING);
    if (hm) {
      const level = hm[1].length;
      const { rules, optional, required } = parseRules(hm[2]);
      const title = stripComments(hm[2]).trim();
      const node: Section = {
        key: slugify(title), title, hint: '',
        required: !(optional && !required), rules, level, children: [],
      };
      while (stack.length && stack[stack.length - 1].level >= level) stack.pop();
      (stack.length ? stack[stack.length - 1].node.children! : root).push(node);
      stack.push({ level, node });
      cur = node;
    } else if (cur) {
      const { rules, optional, required } = parseRules(line);
      if (rules.length) cur.rules = Array.from(new Set([...(cur.rules || []), ...rules]));
      if (optional) cur.required = false;
      if (required) cur.required = true;
      const t = stripComments(line).trim();
      if (t && !cur.hint) cur.hint = t;
    }
  }
  return root;
}

// A bordered, scrollable structure-preview panel (shared by both editors).
function StructurePreview({ md, empty }: { md: string; empty: string }) {
  const parsed = parseTemplateMd(md);
  return (
    <div className="max-h-[26rem] overflow-y-auto rounded-md border bg-muted/20 p-3">
      {parsed.length ? (
        <SectionTree nodes={parsed} />
      ) : (
        <p className="text-xs text-muted-foreground">{empty}</p>
      )}
    </div>
  );
}

// Render a (possibly nested) section tree with indentation + per-node rule badges (atlas #406).
function SectionTree({ nodes, depth = 0 }: { nodes: Section[]; depth?: number }) {
  return (
    <div className="space-y-1">
      {nodes.map((s) => (
        <div key={s.key} style={{ marginLeft: depth ? depth * 14 : 0 }}>
          <span className="inline-flex flex-wrap items-center gap-1">
            <Badge variant={s.required === false ? 'outline' : 'secondary'} title={s.hint || ''}>
              {s.title}{s.required === false ? ' · optional' : ''}
            </Badge>
            {(s.rules || []).map((r) => (
              <Badge key={r} variant="outline" className="text-[9px] border-primary/30 text-primary">
                {r}
              </Badge>
            ))}
          </span>
          {s.children && s.children.length > 0 && <SectionTree nodes={s.children} depth={depth + 1} />}
        </div>
      ))}
    </div>
  );
}

type Draft = { open: boolean; t: TemplateStructure | null; body: string };

export function DocumentTypesManager() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const queryKey = ['ws-doc-templates', slug];

  const { data, isLoading } = useApiQuery<TemplateStructure[]>(
    queryKey,
    `/workspaces/${slug}/document-templates`,
  );
  const templates = data ?? [];

  // Active workflow (methodology) — for the picker + tagging templates by methodology (atlas #399).
  const wfKey = ['ws-workflow', slug];
  const { data: wfData } = useApiQuery<WorkflowInfo>(wfKey, `/workspaces/${slug}/workflow`);
  const [settingWf, setSettingWf] = useState(false);
  const setWorkflow = async (s: string) => {
    setSettingWf(true);
    try {
      await apiFetch(`/workspaces/${slug}/workflow`, { method: 'PUT', body: JSON.stringify({ slug: s }) });
      toast.success('Methodology updated');
      qc.invalidateQueries({ queryKey: wfKey });
    } catch (e: any) {
      toast.error(e?.message || 'Failed to set methodology');
    } finally {
      setSettingWf(false);
    }
  };
  const wfFull = wfData?.workflows_full ?? [];
  const templateWorkflows: Record<string, string[]> = {};
  for (const w of wfFull) {
    for (const cat of Object.values(w.templates || {})) {
      if (!templateWorkflows[cat]) templateWorkflows[cat] = [];
      templateWorkflows[cat].push(w.name);
    }
  }
  const activeWf = wfFull.find((w) => w.slug === wfData?.active);
  const activeCats = new Set<string>(Object.values(activeWf?.templates || {}));
  // Filter the list to the active methodology's template set (so switching changes what shows);
  // "Show all" reveals every document type for editing.
  const [showAll, setShowAll] = useState(false);
  const filtering = !showAll && activeCats.size > 0;
  const shown = filtering ? templates.filter((t) => activeCats.has(t.category_slug)) : templates;

  const [draft, setDraft] = useState<Draft>({ open: false, t: null, body: '' });
  const [saving, setSaving] = useState(false);
  const [editMode, setEditMode] = useState<'form' | 'markdown'>('form');
  const [newMode, setNewMode] = useState<'form' | 'markdown'>('form');
  const [resetting, setResetting] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey });

  // New Document Type (Path A: create the category + structure in one step).
  const [showNew, setShowNew] = useState(false);
  const [nt, setNt] = useState({ name: '', context_type: 'durable_knowledge', body: '' });
  const [creating, setCreating] = useState(false);
  const createType = async () => {
    if (!nt.name.trim()) return;
    setCreating(true);
    try {
      await apiFetch(`/workspaces/${slug}/document-templates`, {
        method: 'POST',
        body: JSON.stringify({ name: nt.name.trim(), default_context_type: nt.context_type, body_md: nt.body }),
      });
      toast.success(`Created document type “${nt.name.trim()}”`);
      setShowNew(false);
      setNt({ name: '', context_type: 'durable_knowledge', body: '' });
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to create document type');
    } finally {
      setCreating(false);
    }
  };
  const deleteType = async (t: TemplateStructure) => {
    if (!t.category_id) return;
    if (!confirm(`Delete document type "${t.name}"? Existing documents keep their content.`)) return;
    try {
      if (t.is_override) {
        await apiFetch(`/workspaces/${slug}/document-templates/${t.category_slug}`, { method: 'DELETE' }).catch(() => {});
      }
      await apiFetch(`/workspaces/${slug}/document-categories/${t.category_id}`, { method: 'DELETE' });
      toast.success(`Deleted “${t.name}”`);
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to delete document type');
    }
  };

  const openEdit = (t: TemplateStructure) => { setEditMode('form'); setDraft({ open: true, t, body: starterMarkdown(t) }); };
  const close = () => setDraft({ open: false, t: null, body: '' });

  const save = async () => {
    if (!draft.t) return;
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/document-templates/${draft.t.category_slug}`, {
        method: 'PUT',
        body: JSON.stringify({ body_md: draft.body }),
      });
      toast.success(`Saved structure for ${draft.t.name}`);
      close();
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save template');
    } finally {
      setSaving(false);
    }
  };

  const reset = async (t: TemplateStructure) => {
    if (!confirm(`Reset "${t.name}" to the platform default structure?`)) return;
    setResetting(t.category_slug);
    try {
      await apiFetch(`/workspaces/${slug}/document-templates/${t.category_slug}`, { method: 'DELETE' });
      toast.success(`Reverted ${t.name} to default`);
      refresh();
    } catch (e: any) {
      toast.error(e?.message || 'Failed to reset');
    } finally {
      setResetting(null);
    }
  };

  return (
    <div className="space-y-6">
      <SettingsHeader
        title="Types"
        description={<>
          Each type = a name, a retrieval bucket, and a required structure (what the structure
          linter checks). Types you create here appear in New Document and can be used by specs on
          any product. Built-ins use the platform default until you customize them. <code>##</code> =
          section, <code>###</code> = subsection; annotate a heading with{' '}
          <code>&lt;!-- optional, ears, ac, min_items:2 --&gt;</code> to set per-section rules
          (enforced by the linter).
        </>}
        action={
          <Button onClick={() => { setNewMode('form'); setShowNew(true); }}>
            <Plus className="h-4 w-4 mr-1" /> New Document Type
          </Button>
        }
      />

      {wfData && (
        <div className="flex flex-wrap items-center gap-2 rounded-md border bg-muted/30 p-3 text-sm">
          <span className="font-medium">Active methodology</span>
          <select
            value={wfData.active}
            onChange={(e) => setWorkflow(e.target.value)}
            disabled={settingWf}
            className="rounded border bg-background px-2 py-1 text-sm"
          >
            {wfData.available.map((w) => (
              <option key={w.slug} value={w.slug}>{w.name}</option>
            ))}
          </select>
          <span className="text-xs text-muted-foreground">
            Drives the issue lifecycle rail and the default document type.
          </span>
          <button
            type="button"
            onClick={() => setShowAll((v) => !v)}
            className="ml-auto rounded border px-2 py-1 text-xs hover:bg-muted"
          >
            {showAll ? `Show only ${wfData.name} templates` : 'Show all document types'}
          </button>
        </div>
      )}

      {isLoading ? (
        <div className="flex items-center text-muted-foreground text-sm">
          <Loader2 className="h-4 w-4 mr-2 animate-spin" /> Loading…
        </div>
      ) : (
        <div className="space-y-3">
          {filtering && (
            <p className="text-xs text-muted-foreground">
              Showing the <span className="font-medium">{wfData?.name}</span> template set
              ({shown.length} of {templates.length} document types).
            </p>
          )}
          {shown.map((t) => (
            <Card key={t.category_slug} className={activeCats.has(t.category_slug) ? 'ring-1 ring-primary' : ''}>
              <CardHeader className="pb-3">
                <div className="flex items-start justify-between gap-3">
                  <CardTitle className="text-base flex flex-wrap items-center gap-2">
                    {t.name}
                    <code className="text-[11px] text-muted-foreground">{t.category_slug}</code>
                    {(templateWorkflows[t.category_slug] || []).map((wn) => (
                      <Badge key={wn} variant="outline" className="text-[10px] border-primary/40 text-primary">
                        {wn}
                      </Badge>
                    ))}
                    {t.context_type && (
                      <Badge variant="secondary" className="text-[10px]" title="Retrieval bucket (context type)">
                        {CTYPE_LABEL[t.context_type] || t.context_type}
                      </Badge>
                    )}
                    {t.is_override ? (
                      <Badge variant="secondary" className="text-[10px]">Customized</Badge>
                    ) : (
                      <Badge variant="outline" className="text-[10px]">Default</Badge>
                    )}
                    {!t.is_builtin && t.category_id && (
                      <Badge variant="outline" className="text-[10px]">Custom</Badge>
                    )}
                  </CardTitle>
                  <div className="flex items-center gap-1 shrink-0">
                    <Button variant="ghost" size="sm" onClick={() => openEdit(t)}>
                      <Pencil className="h-4 w-4 mr-1" /> Edit
                    </Button>
                    {!t.is_builtin && t.category_id && (
                      <Button variant="ghost" size="sm" onClick={() => deleteType(t)}
                              className="text-destructive hover:text-destructive">
                        <Trash2 className="h-4 w-4 mr-1" /> Delete
                      </Button>
                    )}
                    {t.is_override && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => reset(t)}
                        disabled={resetting === t.category_slug}
                      >
                        {resetting === t.category_slug ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          <>
                            <RotateCcw className="h-4 w-4 mr-1" /> Reset
                          </>
                        )}
                      </Button>
                    )}
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                {t.sections.length === 0 ? (
                  <span className="text-xs text-muted-foreground">No sections defined.</span>
                ) : (
                  <SectionTree nodes={t.sections} />
                )}
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Dialog open={showNew} onOpenChange={(o) => !o && setShowNew(false)}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>New Document Type</DialogTitle>
            <DialogDescription>
              A type is created in one step — a name, a retrieval bucket, and (optionally) its
              structure. It becomes available in New Document immediately.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3 py-2">
            <div className="space-y-1.5">
              <Label htmlFor="nt-name">Name</Label>
              <input
                id="nt-name"
                value={nt.name}
                onChange={(e) => setNt({ ...nt, name: e.target.value })}
                placeholder="e.g. Security Review"
                className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="nt-bucket">Retrieval bucket</Label>
              <select
                id="nt-bucket"
                value={nt.context_type}
                onChange={(e) => setNt({ ...nt, context_type: e.target.value })}
                className="w-full rounded-md border bg-background px-2 py-1.5 text-sm"
              >
                {CONTEXT_TYPES.map((c) => <option key={c.v} value={c.v}>{c.l}</option>)}
              </select>
              <p className="text-[11px] text-muted-foreground">
                How documents of this type rank in the agent context supply chain. Default is fine
                for most specs/reference.
              </p>
            </div>
            <div className="space-y-1.5">
              <div className="flex items-center justify-between">
                <Label>Structure (optional)</Label>
                <div className="flex items-center gap-1">
                  <Button type="button" size="sm" variant={newMode === 'form' ? 'secondary' : 'ghost'}
                          onClick={() => setNewMode('form')}>Form</Button>
                  <Button type="button" size="sm" variant={newMode === 'markdown' ? 'secondary' : 'ghost'}
                          onClick={() => setNewMode('markdown')}>Markdown</Button>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {newMode === 'form' ? (
                  <StructureFormEditor
                    key={`new-form-${showNew}`}
                    value={nt.body}
                    onChange={(md) => setNt((p) => ({ ...p, body: md }))}
                  />
                ) : (
                  <textarea
                    id="nt-body"
                    rows={12}
                    value={nt.body}
                    onChange={(e) => setNt({ ...nt, body: e.target.value })}
                    placeholder={'## Goal\nWhat this achieves.\n\n## Requirements <!-- required -->\n### Functional <!-- ac, min_items:2 -->\nThe behaviors.'}
                    className="w-full rounded-md border bg-background p-2 font-mono text-xs"
                  />
                )}
                <StructurePreview md={nt.body} empty="Optional — add sections to define a structure." />
              </div>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowNew(false)} disabled={creating}>Cancel</Button>
            <Button onClick={createType} disabled={creating || !nt.name.trim()}>
              {creating ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Create type
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={draft.open} onOpenChange={(o) => !o && close()}>
        <DialogContent className="max-w-4xl">
          <DialogHeader>
            <DialogTitle>Edit structure — {draft.t?.name}</DialogTitle>
            <DialogDescription>
              <code>##</code> = section, <code>###</code>/<code>####</code> = subsections. Annotate a
              heading with <code>&lt;!-- optional, ears, ac, min_items:2, must_contain:table --&gt;</code>
              to set per-section rules; the first line under a heading is author guidance.
            </DialogDescription>
          </DialogHeader>
          <div className="flex items-center gap-1">
            <Button size="sm" variant={editMode === 'form' ? 'secondary' : 'ghost'}
                    onClick={() => setEditMode('form')}>Form</Button>
            <Button size="sm" variant={editMode === 'markdown' ? 'secondary' : 'ghost'}
                    onClick={() => setEditMode('markdown')}>Markdown</Button>
          </div>
          <div className="grid grid-cols-1 gap-4 py-2 md:grid-cols-2">
            <div className="space-y-1.5">
              {editMode === 'form' ? (
                <>
                  <Label>Sections &amp; rules</Label>
                  <StructureFormEditor
                    key={`${draft.t?.category_slug}-form`}
                    value={draft.body}
                    onChange={(md) => setDraft((d) => ({ ...d, body: md }))}
                  />
                </>
              ) : (
                <>
                  <Label htmlFor="tpl-body">Template (markdown)</Label>
                  <textarea
                    id="tpl-body"
                    rows={18}
                    className="w-full rounded-md border bg-background p-2 font-mono text-xs"
                    value={draft.body}
                    onChange={(e) => setDraft({ ...draft, body: e.target.value })}
                  />
                </>
              )}
            </div>
            <div className="space-y-1.5">
              <Label>Structure preview</Label>
              <StructurePreview md={draft.body} empty="Add sections to define the structure." />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={close} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={save} disabled={saving}>
              {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
