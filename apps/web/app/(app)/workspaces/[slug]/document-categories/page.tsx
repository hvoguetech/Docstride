'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/ui/dialog';
import { Tags, Plus, Pencil, Trash2, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

interface DocCategory {
  id: string;
  workspace_id: string | null;
  slug: string;
  name: string;
  description?: string | null;
  default_context_type: string;
  is_builtin: boolean;
}

// The internal retrieval taxonomy each category maps to.
const CONTEXT_TYPES = [
  { value: 'durable_knowledge', label: 'Durable knowledge' },
  { value: 'decision', label: 'Decision' },
  { value: 'working_state', label: 'Working state' },
  { value: 'transcript', label: 'Transcript' },
];

const CTYPE_LABEL: Record<string, string> = Object.fromEntries(
  CONTEXT_TYPES.map((t) => [t.value, t.label]),
);

type DraftState = {
  open: boolean;
  editing: DocCategory | null;
  name: string;
  default_context_type: string;
  description: string;
};

const EMPTY_DRAFT: DraftState = {
  open: false,
  editing: null,
  name: '',
  default_context_type: 'durable_knowledge',
  description: '',
};

export default function DocumentCategoriesPage() {
  const params = useParams<{ slug: string }>();
  const slug = params.slug;
  const queryClient = useQueryClient();
  const queryKey = ['ws-doc-categories', slug];

  const { data, isLoading } = useApiQuery<DocCategory[]>(
    queryKey,
    `/workspaces/${slug}/document-categories`,
  );
  const categories = data ?? [];
  const builtins = categories.filter((c) => c.is_builtin);
  const custom = categories.filter((c) => !c.is_builtin);

  const [draft, setDraft] = useState<DraftState>(EMPTY_DRAFT);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey });

  const openCreate = () => setDraft({ ...EMPTY_DRAFT, open: true });
  const openEdit = (c: DocCategory) =>
    setDraft({
      open: true,
      editing: c,
      name: c.name,
      default_context_type: c.default_context_type,
      description: c.description ?? '',
    });

  const save = async () => {
    if (!draft.name.trim()) {
      toast.error('Name is required');
      return;
    }
    setSaving(true);
    try {
      const body = JSON.stringify({
        name: draft.name.trim(),
        default_context_type: draft.default_context_type,
        description: draft.description.trim() || null,
      });
      if (draft.editing) {
        await apiFetch(`/workspaces/${slug}/document-categories/${draft.editing.id}`, {
          method: 'PATCH',
          body,
        });
        toast.success('Category updated');
      } else {
        await apiFetch(`/workspaces/${slug}/document-categories`, { method: 'POST', body });
        toast.success('Category created');
      }
      setDraft(EMPTY_DRAFT);
      refresh();
    } catch (err: any) {
      toast.error(err?.message || 'Failed to save category');
    } finally {
      setSaving(false);
    }
  };

  const remove = async (c: DocCategory) => {
    if (!confirm(`Delete category "${c.name}"? Documents keep existing but lose this category.`)) return;
    setDeletingId(c.id);
    try {
      await apiFetch(`/workspaces/${slug}/document-categories/${c.id}`, { method: 'DELETE' });
      toast.success('Category deleted');
      refresh();
    } catch (err: any) {
      toast.error(err?.message || 'Failed to delete category');
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <div className="container mx-auto px-4 py-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Tags className="h-6 w-6" />
            Document Categories
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Categories classify what kind of document something is (Architecture, Product Spec,
            Design Doc, …). Each maps to an internal context type used for agent retrieval.
            Built-ins are shared across every workspace and can't be edited.
          </p>
        </div>
        <Button size="sm" onClick={openCreate}>
          <Plus className="h-4 w-4 mr-2" />
          New Category
        </Button>
      </div>

      {isLoading ? (
        <div className="flex items-center text-muted-foreground text-sm">
          <Loader2 className="h-4 w-4 mr-2 animate-spin" /> Loading…
        </div>
      ) : (
        <div className="space-y-6">
          {/* Workspace categories */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">This workspace</CardTitle>
              <CardDescription>Categories your workspace has added.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {custom.length === 0 && (
                <p className="text-sm text-muted-foreground">No custom categories yet.</p>
              )}
              {custom.map((c) => (
                <div
                  key={c.id}
                  className="flex items-center justify-between gap-3 rounded-md border p-3"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      <Badge variant="outline" className="text-[10px]">
                        {CTYPE_LABEL[c.default_context_type] || c.default_context_type}
                      </Badge>
                      <code className="text-[11px] text-muted-foreground">{c.slug}</code>
                    </div>
                    {c.description && (
                      <p className="text-xs text-muted-foreground mt-0.5 truncate">{c.description}</p>
                    )}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    <Button variant="ghost" size="sm" onClick={() => openEdit(c)}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => remove(c)}
                      disabled={deletingId === c.id}
                    >
                      {deletingId === c.id ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Trash2 className="h-4 w-4 text-destructive" />
                      )}
                    </Button>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          {/* Built-ins */}
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Built-in</CardTitle>
              <CardDescription>Platform defaults available everywhere (read-only).</CardDescription>
            </CardHeader>
            <CardContent className="space-y-2">
              {builtins.map((c) => (
                <div key={c.id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      <Badge variant="outline" className="text-[10px]">
                        {CTYPE_LABEL[c.default_context_type] || c.default_context_type}
                      </Badge>
                      <code className="text-[11px] text-muted-foreground">{c.slug}</code>
                      <Badge variant="secondary" className="text-[10px]">Built-in</Badge>
                    </div>
                    {c.description && (
                      <p className="text-xs text-muted-foreground mt-0.5 truncate">{c.description}</p>
                    )}
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>
        </div>
      )}

      {/* Create / edit dialog */}
      <Dialog open={draft.open} onOpenChange={(o) => !o && setDraft(EMPTY_DRAFT)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{draft.editing ? 'Edit category' : 'New category'}</DialogTitle>
            <DialogDescription>
              {draft.editing
                ? 'Update this workspace category.'
                : 'Add a category for this workspace. The slug is derived from the name.'}
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1.5">
              <Label htmlFor="cat-name">Name</Label>
              <Input
                id="cat-name"
                value={draft.name}
                onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                placeholder="e.g. API Contract"
              />
            </div>
            <div className="space-y-1.5">
              <Label>Default context type</Label>
              <Select
                value={draft.default_context_type}
                onValueChange={(v) => setDraft({ ...draft, default_context_type: v })}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CONTEXT_TYPES.map((t) => (
                    <SelectItem key={t.value} value={t.value}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <p className="text-[11px] text-muted-foreground">
                Used for agent retrieval ranking when a doc of this category omits its own.
              </p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="cat-desc">Description (optional)</Label>
              <Input
                id="cat-desc"
                value={draft.description}
                onChange={(e) => setDraft({ ...draft, description: e.target.value })}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDraft(EMPTY_DRAFT)} disabled={saving}>
              Cancel
            </Button>
            <Button onClick={save} disabled={saving}>
              {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              {draft.editing ? 'Save' : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
