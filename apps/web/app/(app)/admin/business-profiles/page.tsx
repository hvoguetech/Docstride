'use client';

// Platform-admin surface (atlas #658): a superadmin can research + set the Business Profile for ANY
// workspace — so it's pre-populated before that workspace's members join. Reuses the workspace-scoped
// business-profile endpoints (superadmin bypasses the owner/admin gate).

import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Building2, Loader2, Sparkles, ShieldAlert } from 'lucide-react';
import { toast } from 'sonner';

interface Ws { id: string; name: string; slug: string; business_profile?: { website?: string; summary?: string } | null }

export default function AdminBusinessProfilesPage() {
  const { user, loading } = useCurrentUser();
  const [wsSlug, setWsSlug] = useState('');
  const [website, setWebsite] = useState('');
  const [summary, setSummary] = useState('');
  const [researching, setResearching] = useState(false);
  const [saving, setSaving] = useState(false);
  const [seeding, setSeeding] = useState(false);

  const { data: workspaces } = useQuery<Ws[]>({
    queryKey: ['admin-bp-workspaces'],
    queryFn: () => apiFetch<Ws[]>('/admin/ai-stages/workspaces'),
    enabled: !!user?.isSuperadmin,
  });

  const selected = useMemo(() => (workspaces || []).find((w) => w.slug === wsSlug) || null, [workspaces, wsSlug]);
  useEffect(() => {
    setWebsite(selected?.business_profile?.website || '');
    setSummary(selected?.business_profile?.summary || '');
  }, [selected]);

  async function research() {
    if (!wsSlug || !website.trim()) { toast.error('Pick a workspace and enter a website.'); return; }
    setResearching(true);
    try {
      const r = await apiFetch<{ summary: string }>(`/workspaces/${wsSlug}/business-profile/research`,
        { method: 'POST', body: JSON.stringify({ website: website.trim() }) });
      setSummary(r.summary || '');
      toast.success('Drafted a summary — review & edit, then Save.');
    } catch (e: any) { toast.error(e?.message || 'Could not research that website'); }
    finally { setResearching(false); }
  }
  async function save() {
    if (!wsSlug) return;
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${wsSlug}/business-profile`,
        { method: 'PUT', body: JSON.stringify({ website: website.trim() || null, summary: summary.trim() }) });
      toast.success('Saved — members of this workspace will see it.');
    } catch (e: any) { toast.error(e?.message || 'Could not save'); }
    finally { setSaving(false); }
  }
  async function seed() {
    if (!wsSlug) return;
    setSeeding(true);
    try {
      const r = await apiFetch<{ created: number; updated: number }>(`/workspaces/${wsSlug}/business-profile/seed-glossary`,
        { method: 'POST', body: JSON.stringify({ summary: summary.trim() }) });
      const n = (r.created || 0) + (r.updated || 0);
      toast.success(n ? `Added ${n} term${n === 1 ? '' : 's'} (suggested) to the glossary.` : 'No new terms found.');
    } catch (e: any) { toast.error(e?.message || 'Could not seed the glossary'); }
    finally { setSeeding(false); }
  }

  if (loading) return <div className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
  if (!user?.isSuperadmin) {
    return (
      <div className="mx-auto max-w-md py-16 text-center">
        <ShieldAlert className="mx-auto mb-3 h-10 w-10 text-muted-foreground/50" />
        <h1 className="text-lg font-semibold">Platform admins only</h1>
        <p className="mt-1 text-sm text-muted-foreground">This page is restricted to platform superadmins.</p>
      </div>
    );
  }

  return (
    <div className="container max-w-2xl space-y-6 py-8">
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold"><Building2 className="h-6 w-6" /> Business profiles</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Pre-populate any workspace&apos;s business context so its members see it when they join. Grounds product onboarding.
        </p>
      </div>

      <Select value={wsSlug} onValueChange={setWsSlug}>
        <SelectTrigger className="h-9 w-80"><SelectValue placeholder="Select a workspace…" /></SelectTrigger>
        <SelectContent>
          {(workspaces || []).map((w) => (
            <SelectItem key={w.id} value={w.slug}>
              {w.name} <span className="text-muted-foreground">({w.slug})</span>
              {w.business_profile?.summary ? ' ✓' : ''}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      {wsSlug && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{selected?.name}</CardTitle>
            <CardDescription>Paste the company website and let AI draft a summary, then edit &amp; save.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            <div className="flex flex-col gap-2 sm:flex-row">
              <Input placeholder="Company website (e.g. acme.com)" value={website}
                onChange={(e) => setWebsite(e.target.value)} className="sm:flex-1" />
              <Button variant="outline" onClick={research} disabled={researching || !website.trim()} className="gap-1.5">
                {researching ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Research
              </Button>
            </div>
            <Textarea placeholder="A short summary of the business — what it does, its customers, market, model."
              value={summary} onChange={(e) => setSummary(e.target.value)} rows={6} />
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={seed} disabled={seeding || !summary.trim()} className="gap-1.5">
                {seeding ? <Loader2 className="h-4 w-4 animate-spin" /> : <Sparkles className="h-4 w-4" />} Add key terms to glossary
              </Button>
              <Button onClick={save} disabled={saving || !summary.trim()}>
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
