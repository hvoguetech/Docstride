'use client';

import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Card, CardContent } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ArrowLeft, Loader2, Plus, X, Sliders } from 'lucide-react';

interface FieldDef {
  id: string; customer_id: string; key: string; label: string;
  field_type: string; options?: string[] | null; required: boolean; position: number;
}

const FIELD_TYPES = ['text', 'number', 'select', 'date', 'bool'] as const;
const TYPE_COLOR: Record<string, string> = {
  text: '#64748B', number: '#0EA5E9', select: '#8B5CF6', date: '#F59E0B', bool: '#10B981',
};

export default function CustomFieldsPage() {
  const { slug, customerId } = useParams<{ slug: string; customerId: string }>();
  const { data, isLoading, refetch } = useQuery<FieldDef[]>({
    queryKey: ['support-fields', slug, customerId],
    queryFn: () => apiFetch<FieldDef[]>(`/workspaces/${slug}/support/customers/${customerId}/fields`),
  });
  const fields = data ?? [];

  async function remove(id: string) {
    await apiFetch(`/workspaces/${slug}/support/customers/${customerId}/fields/${id}`, { method: 'DELETE' });
    refetch();
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <div>
        <Link href={`/workspaces/${slug}/support`}>
          <Button variant="ghost" size="sm" className="-ml-2 gap-1.5"><ArrowLeft className="h-4 w-4" /> Back</Button>
        </Link>
        <h1 className="mt-2 flex items-center gap-2 text-2xl font-bold"><Sliders className="h-6 w-6" /> Custom fields</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Per-customer ticket attributes. Stored as typed JSONB and validated against this catalog —
          tickets can then be filtered by these fields.
        </p>
      </div>

      <FieldForm slug={slug} customerId={customerId} existing={fields} onSaved={refetch} />

      {isLoading && (
        <div className="flex items-center justify-center py-12 text-muted-foreground">
          <Loader2 className="mr-2 h-5 w-5 animate-spin" /> Loading fields…
        </div>
      )}
      {!isLoading && fields.length === 0 && (
        <p className="py-12 text-center text-sm text-muted-foreground">No custom fields defined yet.</p>
      )}

      <div className="space-y-2">
        {fields.map((f) => (
          <Card key={f.id}>
            <CardContent className="flex items-start justify-between gap-4 py-3">
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{f.label}</span>
                  <code className="rounded bg-muted px-1.5 py-0.5 text-[11px]">{f.key}</code>
                  <Badge variant="outline" className="text-[10px] capitalize"
                         style={{ borderColor: TYPE_COLOR[f.field_type], color: TYPE_COLOR[f.field_type] }}>
                    {f.field_type}
                  </Badge>
                  {f.required && <Badge variant="secondary" className="text-[10px]">required</Badge>}
                </div>
                {f.field_type === 'select' && f.options && f.options.length > 0 && (
                  <div className="text-xs text-muted-foreground">Options: {f.options.join(', ')}</div>
                )}
              </div>
              <Button variant="ghost" size="sm" className="text-muted-foreground hover:text-red-600"
                      onClick={() => remove(f.id)}>
                <X className="h-4 w-4" />
              </Button>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}

function FieldForm({ slug, customerId, existing, onSaved }: {
  slug: string; customerId: string; existing: FieldDef[]; onSaved: () => void;
}) {
  const [key, setKey] = useState('');
  const [label, setLabel] = useState('');
  const [fieldType, setFieldType] = useState<string>('text');
  const [options, setOptions] = useState('');
  const [required, setRequired] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    if (!key.trim() || !label.trim()) { setError('Key and label are required.'); return; }
    if (fieldType === 'select' && !options.trim()) { setError('Select fields need at least one option.'); return; }
    setSaving(true); setError(null);
    try {
      const body: any = {
        key: key.trim(), label: label.trim(), field_type: fieldType,
        required, position: existing.length,
      };
      if (fieldType === 'select') body.options = options.split(',').map((o) => o.trim()).filter(Boolean);
      await apiFetch(`/workspaces/${slug}/support/customers/${customerId}/fields`, {
        method: 'PUT', body: JSON.stringify(body),
      });
      setKey(''); setLabel(''); setOptions(''); setRequired(false); setFieldType('text');
      onSaved();
    } catch (e: any) { setError(e.message || 'Failed to save field'); }
    finally { setSaving(false); }
  }

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label className="text-xs font-medium">Key <span className="text-muted-foreground">(a-z, 0-9, _)</span></label>
            <Input value={key} onChange={(e) => setKey(e.target.value.replace(/[^a-zA-Z0-9_]/g, ''))}
                   placeholder="region" className="h-9" />
          </div>
          <div className="space-y-1">
            <label className="text-xs font-medium">Label</label>
            <Input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Region" className="h-9" />
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label className="text-xs font-medium">Type</label>
            <select value={fieldType} onChange={(e) => setFieldType(e.target.value)}
                    className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm capitalize">
              {FIELD_TYPES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </div>
          {fieldType === 'select' && (
            <div className="space-y-1">
              <label className="text-xs font-medium">Options (comma-sep)</label>
              <Input value={options} onChange={(e) => setOptions(e.target.value)}
                     placeholder="EU, US, APAC" className="h-9" />
            </div>
          )}
        </div>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={required} onChange={(e) => setRequired(e.target.checked)} />
          Required
        </label>
        {error && <div className="text-xs text-red-600">{error}</div>}
        <div className="flex justify-end">
          <Button size="sm" onClick={save} disabled={saving} className="gap-1.5">
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />} Add field
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
