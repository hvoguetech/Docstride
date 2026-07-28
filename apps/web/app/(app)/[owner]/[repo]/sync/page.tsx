'use client';

import { useState, useEffect, useCallback } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Link2, RefreshCw, Save, Trash2, Loader2 } from 'lucide-react';
import Link from 'next/link';

// Atlas axes (fixed) — kept in lock-step with ISSUE_STATUSES / IssuePriority on the API.
const ATLAS_STATUSES = ['open', 'in_progress', 'dev_done', 'closed', 'blocked'];
const DIRECTIONS = ['both', 'push', 'pull'];
const AUTO_CLOSE = ['human_gated', 'auto', 'ignore'];

interface ExternalProject { id: string; name: string; key: string | null }
interface ExternalState { id: string; name: string; type: string | null }
interface SyncMapping {
  id: string;
  provider: string;
  external_project_id: string;
  external_project_name: string | null;
  status_map: Record<string, string>;
  priority_map: Record<string, string>;
  label_map: Record<string, string>;
  direction: string;
  auto_close_policy: string;
  enabled: boolean;
}

const SELECT = 'rounded-md border border-input bg-background px-2 py-1 text-sm';

export default function SyncSettingsPage() {
  const params = useParams();
  const owner = String(params.owner);
  const repo = String(params.repo);
  const base = `/repos/${owner}/${repo}/sync`;

  const [loading, setLoading] = useState(true);
  const [notConnected, setNotConnected] = useState(false);
  const [projects, setProjects] = useState<ExternalProject[]>([]);
  const [states, setStates] = useState<ExternalState[]>([]);
  const [teamId, setTeamId] = useState('');
  const [statusMap, setStatusMap] = useState<Record<string, string>>({});
  const [direction, setDirection] = useState('both');
  const [autoClose, setAutoClose] = useState('human_gated');
  const [enabled, setEnabled] = useState(true);
  const [existing, setExisting] = useState<SyncMapping | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const loadStates = useCallback(async (tid: string) => {
    if (!tid) { setStates([]); return; }
    try {
      setStates(await apiFetch<ExternalState[]>(`${base}/linear/projects/${tid}/states`));
    } catch { setStates([]); }
  }, [base]);

  useEffect(() => {
    (async () => {
      setLoading(true);
      let mapping: SyncMapping | null = null;
      try {
        const rows = await apiFetch<SyncMapping[]>(base);
        mapping = rows.find((m) => m.provider === 'linear') || null;
      } catch { /* ignore */ }
      try {
        setProjects(await apiFetch<ExternalProject[]>(`${base}/linear/projects`));
      } catch {
        // 400 when the workspace has no Linear connection
        if (!mapping) setNotConnected(true);
      }
      if (mapping) {
        setExisting(mapping);
        setTeamId(mapping.external_project_id);
        setStatusMap(mapping.status_map || {});
        setDirection(mapping.direction);
        setAutoClose(mapping.auto_close_policy);
        setEnabled(mapping.enabled);
        loadStates(mapping.external_project_id);
      }
      setLoading(false);
    })();
  }, [base, loadStates]);

  const onPickTeam = (tid: string) => {
    setTeamId(tid);
    setStatusMap({});
    loadStates(tid);
  };

  const teamName = projects.find((p) => p.id === teamId)?.name || existing?.external_project_name || null;

  const save = async () => {
    if (!teamId) { setMsg({ ok: false, text: 'Pick a Linear team first.' }); return; }
    setBusy(true); setMsg(null);
    try {
      const saved = await apiFetch<SyncMapping>(`${base}/linear`, {
        method: 'PUT',
        body: JSON.stringify({
          external_project_id: teamId,
          external_project_name: teamName,
          status_map: statusMap,
          direction,
          auto_close_policy: autoClose,
          enabled,
        }),
      });
      setExisting(saved);
      setMsg({ ok: true, text: 'Saved. New issue changes will sync to Linear.' });
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message || 'Save failed.' });
    } finally { setBusy(false); }
  };

  const resync = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await apiFetch<{ enqueued: number; truncated: boolean }>(
        `${base}/linear/resync`, { method: 'POST' });
      setMsg({ ok: true, text: `Re-queued ${r.enqueued} issue(s)${r.truncated ? ' (capped)' : ''}.` });
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message || 'Resync failed.' });
    } finally { setBusy(false); }
  };

  const remove = async () => {
    setBusy(true); setMsg(null);
    try {
      await apiFetch(`${base}/linear`, { method: 'DELETE' });
      setExisting(null); setTeamId(''); setStatusMap({}); setStates([]);
      setMsg({ ok: true, text: 'Mapping removed.' });
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message || 'Remove failed.' });
    } finally { setBusy(false); }
  };

  if (loading) {
    return <div className="p-6 flex items-center gap-2 text-muted-foreground">
      <Loader2 className="h-4 w-4 animate-spin" /> Loading…</div>;
  }

  return (
    <div className="p-6 max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold flex items-center gap-2"><Link2 className="h-6 w-6" /> Linear sync</h1>
        <p className="text-muted-foreground mt-1">
          Two-way sync between this project&apos;s issues and a Linear team — title, status, comments,
          assignees, and labels. Closing stays human-gated by default: a close in Linear is surfaced
          for review, never auto-applied.
        </p>
      </div>

      {notConnected ? (
        <Card>
          <CardHeader>
            <CardTitle>Linear isn&apos;t connected</CardTitle>
            <CardDescription>
              Connect your Linear workspace first, then come back to map this project to a team.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <Link href="/settings"><Button variant="outline">Go to Settings → Connect Linear</Button></Link>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              Team mapping
              {existing && <Badge variant={existing.enabled ? 'default' : 'secondary'}>
                {existing.enabled ? 'enabled' : 'disabled'}</Badge>}
            </CardTitle>
            <CardDescription>Map this project (1:1) to a Linear team and align statuses.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-5">
            <div className="flex items-center gap-3">
              <label className="w-40 text-sm font-medium">Linear team</label>
              <select className={SELECT} value={teamId} onChange={(e) => onPickTeam(e.target.value)}>
                <option value="">— select a team —</option>
                {projects.map((p) => <option key={p.id} value={p.id}>{p.name}{p.key ? ` (${p.key})` : ''}</option>)}
              </select>
            </div>

            {teamId && (
              <div className="space-y-2">
                <div className="text-sm font-medium">Status mapping</div>
                {ATLAS_STATUSES.map((s) => (
                  <div key={s} className="flex items-center gap-3">
                    <span className="w-40 text-sm text-muted-foreground">{s}</span>
                    <span className="text-muted-foreground">→</span>
                    <select className={SELECT} value={statusMap[s] || ''}
                      onChange={(e) => setStatusMap({ ...statusMap, [s]: e.target.value })}>
                      <option value="">— unmapped —</option>
                      {states.map((st) => <option key={st.id} value={st.id}>{st.name}</option>)}
                    </select>
                  </div>
                ))}
              </div>
            )}

            <div className="flex items-center gap-3">
              <label className="w-40 text-sm font-medium">Direction</label>
              <select className={SELECT} value={direction} onChange={(e) => setDirection(e.target.value)}>
                {DIRECTIONS.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </div>

            <div className="flex items-center gap-3">
              <label className="w-40 text-sm font-medium">On close in Linear</label>
              <select className={SELECT} value={autoClose} onChange={(e) => setAutoClose(e.target.value)}>
                {AUTO_CLOSE.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </div>

            <div className="flex items-center gap-3">
              <label className="w-40 text-sm font-medium">Enabled</label>
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
            </div>

            {msg && <p className={`text-sm ${msg.ok ? 'text-green-600' : 'text-red-600'}`}>{msg.text}</p>}

            <div className="flex items-center gap-2 pt-2">
              <Button onClick={save} disabled={busy}>
                {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
              </Button>
              {existing && (
                <Button variant="outline" onClick={resync} disabled={busy}>
                  <RefreshCw className="h-4 w-4" /> Resync now
                </Button>
              )}
              {existing && (
                <Button variant="ghost" onClick={remove} disabled={busy}>
                  <Trash2 className="h-4 w-4" /> Remove
                </Button>
              )}
            </div>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
