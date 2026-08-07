'use client';

/**
 * Document Properties panel (DMS governance) — typed custom metadata.
 *
 * Renders the workspace's field DEFINITIONS for this doc's type (typed inputs), pre-filled from
 * Document.properties; any values without a matching definition show as free-form rows so nothing
 * is lost. "Fields" edits the workspace field schema. Saves values via PATCH …/properties.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Tags, Plus, X, Loader2, Check, Settings2, Trash2 } from 'lucide-react';
import { toast } from 'sonner';

interface FieldDef {
  id: string;
  key: string;
  label: string;
  field_type: 'text' | 'number' | 'date' | 'select' | 'boolean';
  options?: string[] | null;
  required: boolean;
  category_slug?: string | null;
}
const FIELD_TYPES = ['text', 'number', 'date', 'select', 'boolean'] as const;

export function DocumentPropertiesPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [values, setValues] = useState<Record<string, string>>({});
  const [original, setOriginal] = useState<Record<string, unknown>>({});
  const [fields, setFields] = useState<FieldDef[]>([]);
  const [wsSlug, setWsSlug] = useState<string | null>(null);
  const [categorySlug, setCategorySlug] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const [manageOpen, setManageOpen] = useState(false);
  const [nf, setNf] = useState({ key: '', label: '', field_type: 'text', options: '', required: false, scoped: true });
  const [addingField, setAddingField] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const d = await apiFetch<{ properties?: Record<string, unknown> | null; category_slug?: string | null; workspace_slug?: string | null }>(base);
      const props = d.properties || {};
      setOriginal(props);
      setCategorySlug(d.category_slug ?? null);
      setWsSlug(d.workspace_slug ?? null);
      let defs: FieldDef[] = [];
      if (d.workspace_slug) {
        const q = d.category_slug ? `?category=${encodeURIComponent(d.category_slug)}` : '';
        defs = await apiFetch<FieldDef[]>(`/workspaces/${d.workspace_slug}/document-fields${q}`).catch(() => []);
      }
      setFields(defs);
      const v: Record<string, string> = {};
      for (const f of defs) v[f.key] = props[f.key] == null ? '' : String(props[f.key]);
      for (const [k, val] of Object.entries(props)) if (!(k in v)) v[k] = val == null ? '' : String(val);
      setValues(v);
    } catch { /* leave empty */ } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const setVal = (k: string, val: string) => setValues((cur) => ({ ...cur, [k]: val }));
  const definedKeys = new Set(fields.map((f) => f.key));
  const orphanKeys = Object.keys(values).filter((k) => !definedKeys.has(k));

  const save = async () => {
    setSaving(true);
    try {
      const payload: Record<string, unknown> = {};
      const present = new Set<string>();
      for (const f of fields) {
        present.add(f.key);
        const raw = values[f.key] ?? '';
        if (raw === '') { payload[f.key] = null; continue; }
        payload[f.key] = f.field_type === 'number' ? Number(raw)
          : f.field_type === 'boolean' ? raw === 'true' : raw;
      }
      for (const k of orphanKeys) { present.add(k); payload[k] = (values[k] ?? '') === '' ? null : values[k]; }
      for (const k of Object.keys(original)) if (!present.has(k)) payload[k] = null; // removed → clear
      await apiFetch(`${base}/properties`, { method: 'PATCH', body: JSON.stringify({ properties: payload }) });
      toast.success('Properties saved');
      load();
    } catch (e: any) {
      toast.error(e?.message || 'Could not save properties');
    } finally { setSaving(false); }
  };

  const addFieldDef = async () => {
    if (!wsSlug || !nf.key.trim() || !nf.label.trim() || addingField) return;
    setAddingField(true);
    try {
      await apiFetch(`/workspaces/${wsSlug}/document-fields`, {
        method: 'POST',
        body: JSON.stringify({
          key: nf.key.trim(), label: nf.label.trim(), field_type: nf.field_type, required: nf.required,
          category_slug: nf.scoped ? categorySlug : null,
          options: nf.field_type === 'select' ? nf.options.split(',').map((o) => o.trim()).filter(Boolean) : null,
        }),
      });
      setNf({ key: '', label: '', field_type: 'text', options: '', required: false, scoped: true });
      await load();
    } catch (e: any) { toast.error(e?.message || 'Could not add field'); }
    finally { setAddingField(false); }
  };

  const deleteFieldDef = async (id: string) => {
    if (!wsSlug) return;
    try { await apiFetch(`/workspaces/${wsSlug}/document-fields/${id}`, { method: 'DELETE' }); await load(); }
    catch { toast.error('Could not remove field'); }
  };

  const removeOrphan = (k: string) => setValues((cur) => { const n = { ...cur }; delete n[k]; return n; });

  if (loading) return null;
  const dirty = Object.keys(values).some((k) => String(original[k] ?? '') !== (values[k] ?? ''))
    || Object.keys(original).some((k) => !(k in values));

  return (
    <>
      <Card>
        <CardHeader className="pb-3">
          <div className="flex items-center justify-between">
            <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
              <Tags className="h-4 w-4 text-indigo-500" /> Properties
            </CardTitle>
            <div className="flex items-center gap-1.5">
              {wsSlug && (
                <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs" onClick={() => setManageOpen(true)}>
                  <Settings2 className="h-3.5 w-3.5" /> Fields
                </Button>
              )}
              {dirty && (
                <Button size="sm" className="h-7 gap-1 text-xs" disabled={saving} onClick={save}>
                  {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Save
                </Button>
              )}
            </div>
          </div>
        </CardHeader>
        <CardContent className="space-y-2 pt-0">
          {fields.length === 0 && orphanKeys.length === 0 && (
            <p className="text-xs text-muted-foreground">
              No custom metadata yet.{wsSlug ? ' Define fields via “Fields” to govern this document type.' : ''}
            </p>
          )}
          {fields.map((f) => (
            <div key={f.id} className="flex items-center gap-2">
              <label className="w-1/3 truncate text-xs text-muted-foreground" title={f.label}>
                {f.label}{f.required && <span className="text-destructive"> *</span>}
              </label>
              {f.field_type === 'select' ? (
                <select value={values[f.key] ?? ''} onChange={(e) => setVal(f.key, e.target.value)}
                  className="h-7 flex-1 rounded-md border border-input bg-background px-2 text-xs">
                  <option value="">—</option>
                  {(f.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
                </select>
              ) : f.field_type === 'boolean' ? (
                <select value={values[f.key] ?? ''} onChange={(e) => setVal(f.key, e.target.value)}
                  className="h-7 flex-1 rounded-md border border-input bg-background px-2 text-xs">
                  <option value="">—</option><option value="true">Yes</option><option value="false">No</option>
                </select>
              ) : (
                <Input type={f.field_type === 'number' ? 'number' : f.field_type === 'date' ? 'date' : 'text'}
                  value={values[f.key] ?? ''} onChange={(e) => setVal(f.key, e.target.value)}
                  className="h-7 flex-1 text-xs" />
              )}
            </div>
          ))}
          {orphanKeys.length > 0 && (
            <div className="space-y-1.5 border-t pt-2">
              {orphanKeys.map((k) => (
                <div key={k} className="flex items-center gap-2">
                  <span className="w-1/3 truncate text-xs text-muted-foreground">{k}</span>
                  <Input value={values[k] ?? ''} onChange={(e) => setVal(k, e.target.value)} className="h-7 flex-1 text-xs" />
                  <button type="button" onClick={() => removeOrphan(k)} title="Remove"
                    className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"><X className="h-3.5 w-3.5" /></button>
                </div>
              ))}
            </div>
          )}
          <button type="button" onClick={() => setVal(`field_${Object.keys(values).length + 1}`, '')}
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground">
            <Plus className="h-3.5 w-3.5" /> Add ad-hoc value
          </button>
        </CardContent>
      </Card>

      <Dialog open={manageOpen} onOpenChange={setManageOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Custom fields</DialogTitle>
            <DialogDescription>
              Fields defined for this workspace{categorySlug ? ` (and the “${categorySlug}” type)` : ''}. Values are set per document.
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-56 space-y-1 overflow-y-auto">
            {fields.length === 0 && <p className="text-xs text-muted-foreground">No fields yet.</p>}
            {fields.map((f) => (
              <div key={f.id} className="flex items-center gap-2 rounded-md border px-2 py-1.5 text-xs">
                <span className="font-medium">{f.label}</span>
                <span className="text-muted-foreground">{f.key} · {f.field_type}{f.category_slug ? ` · ${f.category_slug}` : ' · all'}</span>
                <button type="button" onClick={() => deleteFieldDef(f.id)} className="ml-auto text-muted-foreground hover:text-destructive"><Trash2 className="h-3.5 w-3.5" /></button>
              </div>
            ))}
          </div>
          <div className="space-y-2 border-t pt-3">
            <div className="flex gap-2">
              <Input value={nf.label} onChange={(e) => setNf({ ...nf, label: e.target.value })} placeholder="Label (e.g. Owner)" className="h-8 flex-1 text-xs" />
              <Input value={nf.key} onChange={(e) => setNf({ ...nf, key: e.target.value })} placeholder="key" className="h-8 w-28 text-xs" />
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <select value={nf.field_type} onChange={(e) => setNf({ ...nf, field_type: e.target.value })}
                className="h-8 rounded-md border border-input bg-background px-2 text-xs">
                {FIELD_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
              {nf.field_type === 'select' && (
                <Input value={nf.options} onChange={(e) => setNf({ ...nf, options: e.target.value })} placeholder="options, comma-separated" className="h-8 flex-1 text-xs" />
              )}
              <label className="flex items-center gap-1 text-xs text-muted-foreground">
                <input type="checkbox" checked={nf.required} onChange={(e) => setNf({ ...nf, required: e.target.checked })} /> required
              </label>
              {categorySlug && (
                <label className="flex items-center gap-1 text-xs text-muted-foreground" title={`Only for the ${categorySlug} type`}>
                  <input type="checkbox" checked={nf.scoped} onChange={(e) => setNf({ ...nf, scoped: e.target.checked })} /> this type only
                </label>
              )}
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setManageOpen(false)}>Done</Button>
            <Button onClick={addFieldDef} disabled={addingField || !nf.key.trim() || !nf.label.trim()} className="gap-1">
              {addingField ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add field
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}
