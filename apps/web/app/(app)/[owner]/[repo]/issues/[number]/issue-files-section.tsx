'use client';

import { useEffect, useRef, useState } from 'react';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { AlertTriangle, ChevronDown, ChevronRight, FileText, History, Loader2, Upload } from 'lucide-react';
import { BuildsList, type BuildView } from './builds-list';

// Versioned issue files + "built from" snapshots (docs/agent-work-journal-plan.md, part I).
// People upload new versions of the same input (mock data, a design export, a requirements sheet);
// older versions stay downloadable, and each agent PR / commit / hand-off shows which versions it
// was built from — flagged when an input has moved on since.

type UserRef = { username: string; type: string } | null;

type IssueFile = {
  id: string;
  asset_id: string;
  name: string;
  version: number;
  latest_version?: number;
  status: 'current' | 'superseded' | 'deprecated';
  note: string | null;
  uploader: UserRef;
  uploaded_at: string | null;
  size: number;
  url: string;
  deprecated_reason?: string | null;
  deprecated_by?: UserRef;
};

type StaleInput = { type: 'file' | 'spec'; label: string };
type Snapshot = {
  id: string;
  output_kind: 'pr' | 'commit' | 'dev_done';
  output_ref: string | null;
  output_url: string | null;
  created_by: UserRef;
  created_at: string | null;
  files: { asset_id: string; name: string; version: number; read: boolean }[];
  specs: { document_id: string; title: string; revision_number: number | null }[];
  stale: boolean;
  stale_inputs: StaleInput[];
};

function humanSize(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function outputLabel(s: Snapshot) {
  if (s.output_kind === 'pr') return `PR #${s.output_ref}`;
  if (s.output_kind === 'commit') return `Commit ${(s.output_ref || '').slice(0, 8)}`;
  return 'Dev done';
}

export function IssueFilesSection({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;
  const [files, setFiles] = useState<IssueFile[]>([]);
  const [history, setHistory] = useState<IssueFile[]>([]);
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  // Builds and reports from the issue's rounds (docs/agent-loop-plan.md, step 4).
  const [builds, setBuilds] = useState<BuildView[]>([]);
  const [openHistory, setOpenHistory] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A same-name upload waits here until the person picks "new version" or "keep both".
  const [pending, setPending] = useState<{ file: File; existing: IssueFile } | null>(null);
  const [versionOf, setVersionOf] = useState<IssueFile | null>(null);
  const [note, setNote] = useState('');
  const [deprecating, setDeprecating] = useState<IssueFile | null>(null);
  const [reason, setReason] = useState('');
  const newFileRef = useRef<HTMLInputElement>(null);
  const versionRef = useRef<HTMLInputElement>(null);

  const refreshBuilds = () => apiFetch<{ builds: BuildView[] }>(`${base}/builds`).then((r) => setBuilds(r.builds)).catch(() => {});
  const refresh = async () => {
    void refreshBuilds();
    try {
      // peek: looking at the page must not move an agent's "changed since last look" position.
      const [all, built] = await Promise.all([
        apiFetch<{ files: IssueFile[] }>(`${base}/files?include_history=true&peek=true`),
        apiFetch<Snapshot[]>(`${base}/built-from`),
      ]);
      const heads = new Map<string, IssueFile>();
      for (const f of all.files) {
        const h = heads.get(f.asset_id);
        if (!h || f.version > h.version) heads.set(f.asset_id, f);
      }
      setFiles([...heads.values()].sort((a, b) => a.name.localeCompare(b.name)));
      setHistory(all.files);
      setSnapshots(built);
    } catch { /* section stays empty */ }
  };
  useEffect(() => { refresh(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [owner, repo, issueNumber]);

  async function send(path: string, file: File, fields: Record<string, string>) {
    const fd = new FormData();
    fd.append('file', file);
    for (const [k, v] of Object.entries(fields)) if (v) fd.append(k, v);
    const res = await fetch(`${API_URL}/api/v1${path}`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${getToken()}` }, // browser sets the multipart boundary
      body: fd,
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, data };
  }

  async function uploadNew(file: File, mode?: 'new_version' | 'separate', replaces?: string) {
    setBusy(true);
    setError(null);
    try {
      const r = await send(`${base}/files`, file, { mode: mode || '', replaces: replaces || '', note });
      if (r.status === 409 && r.data?.detail?.existing) {
        setPending({ file, existing: r.data.detail.existing });
        return;
      }
      if (!r.ok) throw new Error(typeof r.data.detail === 'string' ? r.data.detail : `Upload failed (${r.status})`);
      setPending(null);
      setNote('');
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Upload failed');
    } finally {
      setBusy(false);
      if (newFileRef.current) newFileRef.current.value = '';
    }
  }

  async function uploadVersion(target: IssueFile, file: File) {
    setBusy(true);
    setError(null);
    try {
      const r = await send(`${base}/files/${target.asset_id}/versions`, file, { note });
      if (!r.ok) throw new Error(typeof r.data.detail === 'string' ? r.data.detail : `Upload failed (${r.status})`);
      setVersionOf(null);
      setNote('');
      await refresh();
    } catch (e: any) {
      setError(e?.message || 'Upload failed');
    } finally {
      setBusy(false);
      if (versionRef.current) versionRef.current.value = '';
    }
  }

  async function setStatus(f: IssueFile, action: 'deprecate' | 'restore') {
    setBusy(true);
    setError(null);
    try {
      await apiFetch(`${base}/files/${f.asset_id}/${action}`, {
        method: 'POST',
        body: action === 'deprecate' ? JSON.stringify({ reason }) : undefined,
      });
      setDeprecating(null);
      setReason('');
      await refresh();
    } catch (e: any) {
      setError(e?.message || `Could not ${action} the file`);
    } finally {
      setBusy(false);
    }
  }

  const versionsOf = (assetId: string) =>
    history.filter((h) => h.asset_id === assetId).sort((a, b) => b.version - a.version);

  return (
    <Card>
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between">
          <div className="flex min-w-0 items-baseline gap-2">
            <CardTitle className="text-sm font-semibold">Files</CardTitle>
            {builds.length > 0 && <span className="truncate text-xs text-muted-foreground">Builds and reports from each round, and the issue’s input files</span>}
          </div>
          <div className="flex items-center gap-2">
            <input ref={newFileRef} type="file" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) uploadNew(f); }} />
            <Button size="sm" variant="outline" disabled={busy} onClick={() => newFileRef.current?.click()}>
              {busy ? <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" /> : <Upload className="h-3.5 w-3.5 mr-1" />}
              Upload file
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {error && <p className="text-xs text-destructive">{error}</p>}

        {pending && (
          <div className="rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/30 p-3 space-y-2">
            <p className="text-xs">
              <span className="font-medium">{pending.existing.name}</span> is already on this issue (v{pending.existing.version}).
            </p>
            <Input placeholder="What changed? (optional)" value={note} onChange={(e) => setNote(e.target.value)} className="h-8 text-xs" />
            <div className="flex gap-2">
              <Button size="sm" disabled={busy} onClick={() => uploadNew(pending.file, 'new_version', pending.existing.asset_id)}>
                New version of {pending.existing.name}
              </Button>
              <Button size="sm" variant="outline" disabled={busy} onClick={() => uploadNew(pending.file, 'separate')}>
                Keep both as separate files
              </Button>
              <Button size="sm" variant="ghost" onClick={() => { setPending(null); setNote(''); }}>Cancel</Button>
            </div>
          </div>
        )}

        {builds.length > 0 && (
          <div className="space-y-1.5">
            <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Builds &amp; reports</h4>
            <BuildsList owner={owner} repo={repo} issueNumber={issueNumber} builds={builds} onRead={refreshBuilds} />
          </div>
        )}
        {builds.length > 0 && (files.length > 0 || pending) && (
          <h4 className="pt-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Input files</h4>
        )}

        {files.length === 0 && !pending && builds.length === 0 && (
          <p className="text-xs text-muted-foreground">No files yet. Files attached to the issue or its comments show up here with their versions.</p>
        )}

        <input ref={versionRef} type="file" className="hidden"
          onChange={(e) => { const f = e.target.files?.[0]; if (f && versionOf) uploadVersion(versionOf, f); }} />

        <ul className="divide-y">
          {files.map((f) => {
            const versions = versionsOf(f.asset_id);
            const open = !!openHistory[f.asset_id];
            return (
              <li key={f.asset_id} className="py-2">
                <div className="flex items-center gap-2">
                  <FileText className="h-4 w-4 text-muted-foreground shrink-0" />
                  <a href={f.url} target="_blank" rel="noreferrer"
                    className={`truncate hover:underline ${f.status === 'deprecated' ? 'line-through text-muted-foreground' : ''}`}>
                    {f.name}
                  </a>
                  <Badge variant="secondary" className="text-[10px]">v{f.version}</Badge>
                  {f.status === 'deprecated' && <Badge variant="outline" className="text-[10px] text-amber-700">Deprecated</Badge>}
                  <span className="text-xs text-muted-foreground truncate">
                    {humanSize(f.size)} · {f.uploader?.username || 'unknown'} · {formatDateTime(f.uploaded_at)}
                  </span>
                  <div className="ml-auto flex items-center gap-1 shrink-0">
                    {versions.length > 1 && (
                      <Button size="sm" variant="ghost" className="h-7 px-2 text-xs"
                        onClick={() => setOpenHistory((o) => ({ ...o, [f.asset_id]: !open }))}>
                        <History className="h-3.5 w-3.5 mr-1" />{versions.length} versions
                        {open ? <ChevronDown className="h-3 w-3 ml-1" /> : <ChevronRight className="h-3 w-3 ml-1" />}
                      </Button>
                    )}
                    <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" disabled={busy}
                      onClick={() => { setVersionOf(f); setNote(''); }}>
                      Upload new version
                    </Button>
                    {f.status === 'deprecated' ? (
                      <Button size="sm" variant="ghost" className="h-7 px-2 text-xs" disabled={busy} onClick={() => setStatus(f, 'restore')}>
                        Restore
                      </Button>
                    ) : (
                      <Button size="sm" variant="ghost" className="h-7 px-2 text-xs text-muted-foreground" disabled={busy}
                        onClick={() => { setDeprecating(f); setReason(''); }}>
                        Deprecate
                      </Button>
                    )}
                  </div>
                </div>
                {f.note && <p className="ml-6 text-xs text-muted-foreground">v{f.version}: {f.note}</p>}
                {f.status === 'deprecated' && f.deprecated_reason && (
                  <p className="ml-6 text-xs text-amber-700">
                    Deprecated{f.deprecated_by ? ` by ${f.deprecated_by.username}` : ''}: {f.deprecated_reason}
                  </p>
                )}

                {versionOf?.asset_id === f.asset_id && (
                  <div className="ml-6 mt-2 flex items-center gap-2">
                    <Input placeholder="What changed? (optional)" value={note} onChange={(e) => setNote(e.target.value)} className="h-8 text-xs" />
                    <Button size="sm" disabled={busy} onClick={() => versionRef.current?.click()}>Choose file</Button>
                    <Button size="sm" variant="ghost" onClick={() => setVersionOf(null)}>Cancel</Button>
                  </div>
                )}
                {deprecating?.asset_id === f.asset_id && (
                  <div className="ml-6 mt-2 flex items-center gap-2">
                    <Input placeholder="Why is this file no longer valid?" value={reason} onChange={(e) => setReason(e.target.value)} className="h-8 text-xs" />
                    <Button size="sm" variant="destructive" disabled={busy || !reason.trim()} onClick={() => setStatus(f, 'deprecate')}>Deprecate</Button>
                    <Button size="sm" variant="ghost" onClick={() => setDeprecating(null)}>Cancel</Button>
                  </div>
                )}

                {open && (
                  <ul className="ml-6 mt-2 space-y-1 border-l pl-3">
                    {versions.map((v) => (
                      <li key={v.id} className="flex items-center gap-2 text-xs">
                        <a href={v.url} target="_blank" rel="noreferrer" className="hover:underline">v{v.version}</a>
                        <Badge variant="outline" className="text-[10px]">{v.status}</Badge>
                        <span className="text-muted-foreground">{v.uploader?.username || 'unknown'} · {formatDateTime(v.uploaded_at)}</span>
                        {v.note && <span className="text-muted-foreground truncate">— {v.note}</span>}
                      </li>
                    ))}
                  </ul>
                )}
              </li>
            );
          })}
        </ul>

        {snapshots.length > 0 && (
          <div className="pt-2 border-t space-y-1.5">
            <h4 className="text-xs font-semibold text-muted-foreground uppercase tracking-wide">Built from</h4>
            {snapshots.map((s) => {
              const inputs = [
                ...s.files.filter((f) => f.read).map((f) => `${f.name} v${f.version}`),
                ...s.specs.map((d) => `${d.title}${d.revision_number != null ? ` v${d.revision_number}` : ''}`),
              ];
              const unread = s.files.filter((f) => !f.read);
              return (
                <div key={s.id} className="text-xs">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    {s.output_url ? (
                      <a href={s.output_url} target="_blank" rel="noreferrer" className="font-medium hover:underline">{outputLabel(s)}</a>
                    ) : (
                      <span className="font-medium">{outputLabel(s)}</span>
                    )}
                    <span className="text-muted-foreground">· built from {inputs.length ? inputs.join(', ') : 'no files read'}</span>
                    {s.stale && (
                      <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-300">
                        <AlertTriangle className="h-3 w-3 mr-1" />Built from an older version
                      </Badge>
                    )}
                  </div>
                  {s.stale && <p className="ml-2 text-amber-700">{s.stale_inputs.map((i) => i.label).join(' · ')}</p>}
                  {unread.length > 0 && (
                    <p className="ml-2 text-muted-foreground">Not read: {unread.map((f) => `${f.name} v${f.version}`).join(', ')}</p>
                  )}
                  <p className="ml-2 text-muted-foreground">{s.created_by?.username || 'agent'} · {formatDateTime(s.created_at)}</p>
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
