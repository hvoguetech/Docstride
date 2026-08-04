'use client';

/**
 * Document Properties panel (DMS governance) — custom metadata as editable key/value fields.
 *
 * Reads/writes Document.properties via PATCH …/properties (merge; null clears a key). This is the
 * free-form v1; the typed, per-document-type field definitions (document-fields) drive a richer
 * schema-based editor next. Self-hides while loading.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Tags, Plus, X, Loader2, Check } from 'lucide-react';
import { toast } from 'sonner';

type Row = { key: string; value: string };

export function DocumentPropertiesPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [rows, setRows] = useState<Row[]>([]);
  const [original, setOriginal] = useState<Record<string, unknown>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const d = await apiFetch<{ properties?: Record<string, unknown> | null }>(base);
      const props = d.properties || {};
      setOriginal(props);
      setRows(Object.entries(props).map(([key, value]) => ({ key, value: value == null ? '' : String(value) })));
    } catch { /* leave empty */ } finally { setLoading(false); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const setRow = (i: number, patch: Partial<Row>) =>
    setRows((cur) => cur.map((r, idx) => (idx === i ? { ...r, ...patch } : r)));
  const addRow = () => setRows((cur) => [...cur, { key: '', value: '' }]);
  const removeRow = (i: number) => setRows((cur) => cur.filter((_, idx) => idx !== i));

  const save = async () => {
    setSaving(true);
    try {
      // Build the merge payload: present keys → value; keys that were removed → null (clear).
      const payload: Record<string, unknown> = {};
      const present = new Set<string>();
      for (const r of rows) {
        const k = r.key.trim();
        if (!k) continue;
        present.add(k);
        payload[k] = r.value;
      }
      for (const k of Object.keys(original)) if (!present.has(k)) payload[k] = null;
      await apiFetch(`${base}/properties`, { method: 'PATCH', body: JSON.stringify({ properties: payload }) });
      toast.success('Properties saved');
      load();
    } catch (e: any) {
      toast.error(e?.message || 'Could not save properties');
    } finally { setSaving(false); }
  };

  if (loading) return null;

  const dirty =
    rows.length !== Object.keys(original).length ||
    rows.some((r) => String(original[r.key] ?? '') !== r.value || !(r.key in original));

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
            <Tags className="h-4 w-4 text-indigo-500" /> Properties
          </CardTitle>
          <div className="flex items-center gap-1.5">
            <Button variant="ghost" size="sm" className="h-7 gap-1 text-xs" onClick={addRow}>
              <Plus className="h-3.5 w-3.5" /> Field
            </Button>
            {dirty && (
              <Button size="sm" className="h-7 gap-1 text-xs" disabled={saving} onClick={save}>
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />} Save
              </Button>
            )}
          </div>
        </div>
      </CardHeader>
      <CardContent className="pt-0">
        {rows.length === 0 ? (
          <p className="text-xs text-muted-foreground">
            No custom metadata yet. Add fields (e.g. Owner, Department, Review date) to govern this document.
          </p>
        ) : (
          <div className="space-y-1.5">
            {rows.map((r, i) => (
              <div key={i} className="flex items-center gap-1.5">
                <Input value={r.key} onChange={(e) => setRow(i, { key: e.target.value })}
                  placeholder="Field" className="h-7 w-1/3 text-xs" />
                <Input value={r.value} onChange={(e) => setRow(i, { value: e.target.value })}
                  placeholder="Value" className="h-7 flex-1 text-xs" />
                <button type="button" onClick={() => removeRow(i)}
                  className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground" title="Remove">
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
