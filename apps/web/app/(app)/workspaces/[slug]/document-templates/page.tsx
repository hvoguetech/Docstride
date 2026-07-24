'use client';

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
import { FileStack, Pencil, RotateCcw, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

interface Section {
  key: string;
  title: string;
  hint?: string;
  required?: boolean;
}

interface TemplateStructure {
  category_slug: string;
  name: string;
  body_md: string;
  sections: Section[];
  is_override: boolean;
  scope_used: string;
}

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
  return t.sections
    .map((s) => `## ${s.title}${s.required === false ? ' <!-- optional -->' : ''}\n${s.hint || ''}`.trimEnd())
    .join('\n\n');
}

type Draft = { open: boolean; t: TemplateStructure | null; body: string };

export default function DocumentTemplatesPage() {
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
  const [resetting, setResetting] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey });

  const openEdit = (t: TemplateStructure) => setDraft({ open: true, t, body: starterMarkdown(t) });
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
    <div className="container mx-auto px-4 py-6 space-y-6">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <FileStack className="h-6 w-6" />
          Document Templates
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          The required structure for each document type — what the structure linter checks against.
          Edit a type&rsquo;s sections as markdown (one <code>##</code> heading per section; add{' '}
          <code>&lt;!-- optional --&gt;</code> to a heading for a non-required section). Types you
          haven&rsquo;t edited use the platform default.
        </p>
      </div>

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
                    {t.is_override ? (
                      <Badge variant="secondary" className="text-[10px]">Customized</Badge>
                    ) : (
                      <Badge variant="outline" className="text-[10px]">Default</Badge>
                    )}
                  </CardTitle>
                  <div className="flex items-center gap-1 shrink-0">
                    <Button variant="ghost" size="sm" onClick={() => openEdit(t)}>
                      <Pencil className="h-4 w-4 mr-1" /> Edit
                    </Button>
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
                <div className="flex flex-wrap gap-1.5">
                  {t.sections.map((s) => (
                    <Badge
                      key={s.key}
                      variant={s.required === false ? 'outline' : 'secondary'}
                      title={s.hint || ''}
                    >
                      {s.title}
                      {s.required === false ? ' · optional' : ''}
                    </Badge>
                  ))}
                  {t.sections.length === 0 && (
                    <span className="text-xs text-muted-foreground">No sections defined.</span>
                  )}
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      <Dialog open={draft.open} onOpenChange={(o) => !o && close()}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Edit structure — {draft.t?.name}</DialogTitle>
            <DialogDescription>
              One <code>##</code> heading per section. Add <code>&lt;!-- optional --&gt;</code> to a
              heading to make it non-required; the first line under a heading is author guidance.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-1.5 py-2">
            <Label htmlFor="tpl-body">Template (markdown)</Label>
            <textarea
              id="tpl-body"
              rows={16}
              className="w-full rounded-md border bg-background p-2 font-mono text-xs"
              value={draft.body}
              onChange={(e) => setDraft({ ...draft, body: e.target.value })}
            />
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
