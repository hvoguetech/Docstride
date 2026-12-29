'use client';

/** Manage this project's issue templates: add, edit and delete. */
import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { apiFetch } from '@/lib/use-api';
import { ESTIMATES, pointsLabel } from '@/lib/issue-fields';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog';

export type IssueTemplate = {
  id: string; name: string; title: string; body: string; type: string; priority: string;
  estimate: number | null; label_ids: string[];
};
export type TemplateDraft = Omit<IssueTemplate, 'id'> & { id: string | null };

const select = 'h-9 w-full rounded-md border border-input bg-background px-2 text-[13px] outline-none focus-visible:ring-2 focus-visible:ring-ring';

export function TemplatesDialog({ owner, repo, open, onOpenChange, templates, draft, onChanged }: {
  owner: string;
  repo: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  templates: IssueTemplate[];
  draft: TemplateDraft;        // what "New template" starts from: the issue being written
  onChanged: () => void;
}) {
  const [form, setForm] = useState<TemplateDraft | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (!open) setForm(null); }, [open]);
  const base = `/repos/${owner}/${repo}/issue-templates`;
  const set = <K extends keyof TemplateDraft>(k: K, v: TemplateDraft[K]) => setForm((f) => (f ? { ...f, [k]: v } : f));

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!form?.name.trim() || busy) return;
    setBusy(true);
    try {
      const { id, ...body } = form;
      await apiFetch(id ? `${base}/${id}` : base, { method: id ? 'PATCH' : 'POST', body: JSON.stringify(body) });
      setForm(null);
      onChanged();
      toast.success('Template saved');
    } catch (err: any) {
      toast.error(err?.message || 'Could not save the template');
    } finally { setBusy(false); }
  };
  const remove = async (t: IssueTemplate) => {
    if (!window.confirm(`Delete the template “${t.name}”? Issues made from it stay.`)) return;
    try { await apiFetch(`${base}/${t.id}`, { method: 'DELETE' }); onChanged(); }
    catch (err: any) { toast.error(err?.message || 'Could not delete the template'); }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="pointer-events-auto max-h-[85vh] max-w-[520px] overflow-y-auto">
        <DialogHeader><DialogTitle>{form ? (form.id ? 'Edit template' : 'New template') : 'Issue templates'}</DialogTitle></DialogHeader>
        {!form ? (
          <div className="space-y-1">
            {templates.length === 0 && <p className="py-2 text-[13px] text-muted-foreground">No templates yet.</p>}
            {templates.map((t) => (
              <div key={t.id} className="flex items-center gap-2 rounded-md border border-border px-3 py-2">
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{t.name}</span>
                <span className="text-[12px] capitalize text-muted-foreground">{t.type}</span>
                <Button type="button" variant="ghost" size="sm" aria-label={`Edit ${t.name}`} onClick={() => setForm(t)}><Pencil className="h-3.5 w-3.5" /></Button>
                <Button type="button" variant="ghost" size="sm" aria-label={`Delete ${t.name}`} onClick={() => void remove(t)}><Trash2 className="h-3.5 w-3.5" /></Button>
              </div>
            ))}
            <Button type="button" variant="outline" size="sm" className="mt-2 gap-1.5" onClick={() => setForm(draft)}>
              <Plus className="h-3.5 w-3.5" /> New template
            </Button>
            <p className="text-[12px] text-muted-foreground">A new template starts with what you have typed in the issue.</p>
          </div>
        ) : (
          <form onSubmit={save} className="space-y-2.5">
            <Input autoFocus aria-label="Template name" placeholder="Template name, e.g. Bug report" maxLength={80} value={form.name} onChange={(e) => set('name', e.target.value)} />
            <Input aria-label="Issue title" placeholder="Issue title starts with…" maxLength={255} value={form.title} onChange={(e) => set('title', e.target.value)} />
            <Textarea aria-label="Description" placeholder="Description (Markdown)" rows={7} value={form.body} onChange={(e) => set('body', e.target.value)} />
            <div className="grid grid-cols-3 gap-2">
              <select aria-label="Type" className={select} value={form.type} onChange={(e) => set('type', e.target.value)}>
                {['task', 'bug', 'feature', 'epic', 'chore', 'ticket'].map((t) => <option key={t} value={t}>{t[0].toUpperCase() + t.slice(1)}</option>)}
              </select>
              <select aria-label="Priority" className={select} value={form.priority} onChange={(e) => set('priority', e.target.value)}>
                {['critical', 'high', 'normal', 'low'].map((p) => <option key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</option>)}
              </select>
              <select aria-label="Estimate" className={select} value={form.estimate ?? ''} onChange={(e) => set('estimate', e.target.value ? Number(e.target.value) : null)}>
                <option value="">No estimate</option>
                {ESTIMATES.map((n) => <option key={n} value={n}>{pointsLabel(n)}</option>)}
              </select>
            </div>
            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="outline" size="sm" onClick={() => setForm(null)}>Back</Button>
              <Button type="submit" size="sm" disabled={busy || !form.name.trim()}>Save template</Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
