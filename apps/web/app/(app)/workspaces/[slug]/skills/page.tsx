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
import { Textarea } from '@/components/ui/textarea';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Sparkles, Plus, Pencil, Trash2, Loader2, UploadCloud } from 'lucide-react';
import { toast } from 'sonner';

interface SkillSummary {
  id: string; slug: string; name: string; description: string;
  is_active: boolean; version: number; updated_at: string;
}
interface SkillDetail extends SkillSummary { body: string; }

type Draft = {
  open: boolean; editingSlug: string | null;
  name: string; description: string; body: string; is_active: boolean;
};
const EMPTY: Draft = { open: false, editingSlug: null, name: '', description: '', body: '', is_active: true };

export default function SkillsPage() {
  const { slug } = useParams<{ slug: string }>();
  const qc = useQueryClient();
  const key = ['ws-skills', slug];
  const { data, isLoading } = useApiQuery<SkillSummary[]>(key, `/workspaces/${slug}/skills`);
  const skills = data ?? [];

  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [publishing, setPublishing] = useState(false);

  const refresh = () => qc.invalidateQueries({ queryKey: key });

  const openCreate = () => setDraft({ ...EMPTY, open: true });
  const openEdit = async (s: SkillSummary) => {
    try {
      const full = await apiFetch<SkillDetail>(`/workspaces/${slug}/skills/${s.slug}`);
      setDraft({ open: true, editingSlug: s.slug, name: full.name, description: full.description,
        body: full.body || '', is_active: full.is_active });
    } catch (e: any) { toast.error(e?.message || 'Failed to load skill'); }
  };

  const save = async () => {
    if (!draft.name.trim() || !draft.description.trim()) {
      toast.error('Name and description are required'); return;
    }
    setSaving(true);
    try {
      const payload = JSON.stringify({
        name: draft.name.trim(), description: draft.description.trim(),
        body: draft.body, is_active: draft.is_active,
      });
      if (draft.editingSlug) {
        await apiFetch(`/workspaces/${slug}/skills/${draft.editingSlug}`, { method: 'PATCH', body: payload });
        toast.success('Skill updated');
      } else {
        await apiFetch(`/workspaces/${slug}/skills`, { method: 'POST', body: payload });
        toast.success('Skill created');
      }
      setDraft(EMPTY); refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to save skill'); }
    finally { setSaving(false); }
  };

  const remove = async (s: SkillSummary) => {
    if (!confirm(`Delete skill "${s.name}"?`)) return;
    setBusy(s.slug);
    try { await apiFetch(`/workspaces/${slug}/skills/${s.slug}`, { method: 'DELETE' }); toast.success('Deleted'); refresh(); }
    catch (e: any) { toast.error(e?.message || 'Failed to delete'); }
    finally { setBusy(null); }
  };

  const publish = async () => {
    setPublishing(true);
    try {
      const res = await apiFetch<{ skill_count: number; key: string }>(
        `/workspaces/${slug}/skills/bundle`, { method: 'POST' });
      toast.success(`Published ${res.skill_count} skill(s) → ${res.key}`);
    } catch (e: any) { toast.error(e?.message || 'Publish failed — is object storage configured?'); }
    finally { setPublishing(false); }
  };

  const [installing, setInstalling] = useState(false);
  const installDefaults = async () => {
    setInstalling(true);
    try {
      const res = await apiFetch<{ created: number; updated: number; total: number }>(
        `/workspaces/${slug}/skills/install-defaults`, { method: 'POST' });
      toast.success(`Must-have skills: ${res.created} added, ${res.updated} updated (${res.total} total)`);
      refresh();
    } catch (e: any) { toast.error(e?.message || 'Failed to install default skills'); }
    finally { setInstalling(false); }
  };

  return (
    <div className="container mx-auto px-4 py-6 space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Sparkles className="h-6 w-6" /> Skills
          </h1>
          <p className="text-sm text-muted-foreground mt-1 max-w-3xl">
            Reusable capability guides (SKILL.md-style) your agents discover on demand and follow.
            The database is the source of truth; agents pull them at runtime via the MCP, or hydrate
            them to disk from this workspace's storage bucket at container start — nothing is baked
            into the agent image.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={installDefaults} disabled={installing}
                  title="Install/refresh the product's must-have skills for this workspace">
            {installing ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <Sparkles className="h-4 w-4 mr-2" />}
            Install must-have skills
          </Button>
          <Button variant="outline" size="sm" onClick={publish} disabled={publishing || skills.length === 0}
                  title="Materialize active skills as SKILL.md files into the workspace bucket">
            {publishing ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : <UploadCloud className="h-4 w-4 mr-2" />}
            Publish to bucket
          </Button>
          <Button size="sm" onClick={openCreate}><Plus className="h-4 w-4 mr-2" />New Skill</Button>
        </div>
      </div>

      {isLoading ? (
        <div className="flex items-center text-muted-foreground text-sm">
          <Loader2 className="h-4 w-4 mr-2 animate-spin" /> Loading…
        </div>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Workspace skills</CardTitle>
            <CardDescription>Human-authored; agents read them.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {skills.length === 0 && <p className="text-sm text-muted-foreground">No skills yet.</p>}
            {skills.map((s) => (
              <div key={s.id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium">{s.name}</span>
                    <code className="text-[11px] text-muted-foreground">{s.slug}</code>
                    {!s.is_active && <Badge variant="secondary" className="text-[10px]">Inactive</Badge>}
                    <Badge variant="outline" className="text-[10px]">v{s.version}</Badge>
                  </div>
                  <p className="text-xs text-muted-foreground mt-0.5 truncate">{s.description}</p>
                </div>
                <div className="flex items-center gap-1 shrink-0">
                  <Button variant="ghost" size="sm" onClick={() => openEdit(s)}><Pencil className="h-4 w-4" /></Button>
                  <Button variant="ghost" size="sm" onClick={() => remove(s)} disabled={busy === s.slug}>
                    {busy === s.slug ? <Loader2 className="h-4 w-4 animate-spin" /> : <Trash2 className="h-4 w-4 text-destructive" />}
                  </Button>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <Dialog open={draft.open} onOpenChange={(o) => !o && setDraft(EMPTY)}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>{draft.editingSlug ? 'Edit skill' : 'New skill'}</DialogTitle>
            <DialogDescription>
              A skill = a name, a when-to-use description (how the agent decides to use it), and the
              instructions body.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-1.5">
              <Label htmlFor="sk-name">Name</Label>
              <Input id="sk-name" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                     placeholder="e.g. Deploy to Railway" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sk-desc">When to use (description)</Label>
              <Textarea id="sk-desc" rows={2} value={draft.description}
                        onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                        placeholder="Use when deploying a service to Railway…" />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sk-body">Instructions (SKILL.md body, markdown)</Label>
              <Textarea id="sk-body" rows={12} className="font-mono text-xs" value={draft.body}
                        onChange={(e) => setDraft({ ...draft, body: e.target.value })}
                        placeholder="## Steps&#10;1. …" />
            </div>
            <div className="flex items-center gap-2">
              <Checkbox id="sk-active" checked={draft.is_active}
                        onCheckedChange={(v) => setDraft({ ...draft, is_active: v === true })} />
              <Label htmlFor="sk-active" className="font-normal">Active (available to agents)</Label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDraft(EMPTY)} disabled={saving}>Cancel</Button>
            <Button onClick={save} disabled={saving}>
              {saving ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              {draft.editingSlug ? 'Save' : 'Create'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
