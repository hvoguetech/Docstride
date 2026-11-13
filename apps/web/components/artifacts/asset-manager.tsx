'use client';

import { useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  Upload,
  Download,
  Link2,
  Trash2,
  Globe,
  Lock,
  Package,
  Loader2,
  CheckCircle2,
  ChevronRight,
  ChevronDown,
} from 'lucide-react';

import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Progress } from '@/components/ui/progress';
import { StatusPill } from '@/components/ui/status-pill';
import { useDialogs } from '@/components/ui/prompt-dialog';
import { cn } from '@/lib/utils';
import { resolveUploadUrl } from '@/lib/upload-url';

export interface Artifact {
  id: string;
  owner_type: string;
  name: string;
  kind: string;
  platform?: string | null;
  label?: string | null;
  upload_state: string;
  size_bytes?: number | null;
  checksum?: string | null;
  is_public: boolean;
  download_url: string;
  download_count: number;
  uploaded_by?: string | null;
  created_at: string;
  fixed_issues?: { number: number; title: string; state: string }[];
  fixed_count?: number;
}

function formatBytes(n?: number | null): string {
  if (!n) return '—';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0;
  let v = n;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`;
}

function deriveKind(name: string): { kind: string; platform?: string } {
  const ext = name.split('.').pop()?.toLowerCase() || '';
  if (ext === 'apk') return { kind: 'apk', platform: 'android' };
  if (ext === 'aab') return { kind: 'aab', platform: 'android' };
  if (ext === 'ipa') return { kind: 'binary', platform: 'ios' };
  if (['zip', 'tar', 'gz', 'tgz'].includes(ext)) return { kind: 'archive' };
  if (['bin', 'exe', 'dmg', 'app'].includes(ext)) return { kind: 'binary' };
  return { kind: 'other' };
}

/** PUT a file with upload-progress (fetch has no upload progress, so use XHR). */
function putWithProgress(
  url: string,
  file: File,
  opts: { auth?: string | null; onProgress: (pct: number) => void }
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('PUT', url);
    if (opts.auth) xhr.setRequestHeader('Authorization', `Bearer ${opts.auth}`);
    if (file.type) xhr.setRequestHeader('Content-Type', file.type);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) opts.onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new Error(`Upload failed (HTTP ${xhr.status})`));
    xhr.onerror = () => reject(new Error('Upload network error'));
    xhr.send(file);
  });
}

export function AssetManager({
  owner,
  repo,
  ownerType,
  ownerRef,
  repoIsPublic = false,
  compact = false,
}: {
  owner: string;
  repo: string;
  ownerType: 'release' | 'issue' | 'milestone';
  ownerRef: string | number;
  repoIsPublic?: boolean;
  /** One row (icon · Artifacts · count · upload) for a side panel; the list shows only when there
   *  are artifacts (the issue page). */
  compact?: boolean;
}) {
  const queryClient = useQueryClient();
  const { confirm, node: dialogs } = useDialogs();   // the app's own confirmation dialog, not the browser's popup
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [showHistory, setShowHistory] = useState(false);   // older builds are collapsed by default
  const [expandedFixed, setExpandedFixed] = useState<string | null>(null);  // which build's fixed-issues list is open

  const listPath =
    ownerType === 'release'
      ? `/repos/${owner}/${repo}/releases/${ownerRef}/assets`
      : ownerType === 'milestone'
        ? `/repos/${owner}/${repo}/issues/milestones/${ownerRef}/assets`
        : `/repos/${owner}/${repo}/issues/${ownerRef}/assets`;
  const queryKey = ['assets', owner, repo, ownerType, String(ownerRef)];
  const assetPath = (id: string) => `/repos/${owner}/${repo}/assets/${id}`;

  const { data: assets = [], isLoading } = useApiQuery<Artifact[]>(queryKey, listPath);
  const refresh = () => queryClient.invalidateQueries({ queryKey });

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const file = files[0];
    setUploading(true);
    setProgress(0);
    try {
      const { kind, platform } = deriveKind(file.name);
      // 1) init → upload URL (presigned S3, or our local route)
      const init = await apiFetch<{
        artifact_id: string;
        upload_url: string;
        is_presigned: boolean;
      }>(listPath, {
        method: 'POST',
        body: JSON.stringify({
          name: file.name,
          content_type: file.type || 'application/octet-stream',
          size_bytes: file.size,
          kind,
          platform,
          label: file.name,
        }),
      });

      // 2) PUT bytes — directly to S3 (presigned, no auth) or to our API (with auth)
      const url = resolveUploadUrl(API_URL, init.upload_url, init.is_presigned);
      await putWithProgress(url, file, {
        auth: init.is_presigned ? null : getToken(),
        onProgress: setProgress,
      });

      // 3) finalize
      await apiFetch(`${assetPath(init.artifact_id)}/complete`, {
        method: 'POST',
        body: JSON.stringify({}),
      });

      toast.success(`Uploaded ${file.name}`);
      refresh();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Upload failed');
    } finally {
      setUploading(false);
      setProgress(0);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const copyLink = (a: Artifact) => {
    const link = `${API_URL}${a.download_url}`;
    navigator.clipboard.writeText(link).then(
      () => toast.success('Download link copied'),
      () => toast.error('Could not copy link')
    );
    if (!a.is_public && !repoIsPublic) {
      toast.info('This artifact is private — toggle “Public” so the link works for others.');
    }
  };

  const togglePublic = async (a: Artifact) => {
    setBusyId(a.id);
    try {
      await apiFetch(`${assetPath(a.id)}/share`, {
        method: 'POST',
        body: JSON.stringify({ is_public: !a.is_public }),
      });
      toast.success(a.is_public ? 'Artifact set to private' : 'Artifact is now public');
      refresh();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to update sharing');
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (a: Artifact) => {
    const ok = await confirm({
      title: 'Delete artifact',
      description: `“${a.name}” will be permanently deleted. This cannot be undone.`,
      confirmText: 'Delete',
      destructive: true,
    });
    if (!ok) return;
    setBusyId(a.id);
    try {
      await apiFetch(assetPath(a.id), { method: 'DELETE' });
      toast.success('Artifact deleted');
      refresh();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to delete');
    } finally {
      setBusyId(null);
    }
  };

  const renderRow = (a: Artifact, latest: boolean) => (
    <div key={a.id} className="px-3 py-2.5 text-sm">
      <div className="flex items-center gap-3">
        <Package className="h-4 w-4 shrink-0 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span className="truncate font-medium">{a.name}</span>
            {latest && <Badge className="text-[10px]">Latest</Badge>}
            {a.platform && <Badge variant="secondary" className="text-[10px]">{a.platform}</Badge>}
            <Badge variant="outline" className="text-[10px] uppercase">{a.kind}</Badge>
            {a.is_public ? (
              <Badge variant="outline" className="gap-1 text-[10px] text-green-600"><Globe className="h-3 w-3" />public</Badge>
            ) : (
              <Badge variant="outline" className="gap-1 text-[10px] text-muted-foreground"><Lock className="h-3 w-3" />private</Badge>
            )}
          </div>
          <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
            <span>{formatBytes(a.size_bytes)}</span>
            {a.upload_state !== 'ready' && <StatusPill status={a.upload_state} />}
            {a.checksum && <span className="font-mono" title={a.checksum}>sha256:{a.checksum.slice(0, 10)}</span>}
            <span>{a.download_count} downloads</span>
            {a.uploaded_by && <span>by {a.uploaded_by}</span>}
            {(a.fixed_count ?? 0) > 0 && (
              <button
                type="button"
                className="inline-flex items-center gap-1 text-primary hover:underline"
                onClick={() => setExpandedFixed(expandedFixed === a.id ? null : a.id)}
              >
                <CheckCircle2 className="h-3 w-3" /> Fixes {a.fixed_count} issue{a.fixed_count === 1 ? '' : 's'}
              </button>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Button size="sm" variant="ghost" className="h-7 w-7 p-0" title="Download" asChild>
            <a href={`${API_URL}${a.download_url}`} target="_blank" rel="noopener noreferrer"><Download className="h-3.5 w-3.5" /></a>
          </Button>
          <Button size="sm" variant="ghost" className="h-7 w-7 p-0" title="Copy link" onClick={() => copyLink(a)}>
            <Link2 className="h-3.5 w-3.5" />
          </Button>
          <Button size="sm" variant="ghost" className="h-7 px-2 text-[11px]" disabled={busyId === a.id} onClick={() => togglePublic(a)}>
            {a.is_public ? 'Make private' : 'Make public'}
          </Button>
          <Button size="sm" variant="ghost" className="h-7 w-7 p-0 text-red-600" title="Delete" disabled={busyId === a.id} onClick={() => remove(a)}>
            <Trash2 className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>
      {expandedFixed === a.id && (a.fixed_issues?.length ?? 0) > 0 && (
        <div className="mt-2 ml-7 flex flex-wrap gap-1.5">
          {a.fixed_issues!.map((i) => (
            <Badge key={i.number} variant="outline" className="text-[10px]" title={i.title}>
              #{i.number} {i.title.length > 32 ? i.title.slice(0, 32) + '…' : i.title}
            </Badge>
          ))}
        </div>
      )}
    </div>
  );

  // Narrow layout for the issue page's side panel: name and actions on one line, details below.
  const iconBtn = 'grid h-6 w-6 shrink-0 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50';
  const renderCompactRow = (a: Artifact, latest: boolean) => (
    <div key={a.id} className="px-2.5 py-2 text-[12.5px]">
      <div className="flex items-center gap-1.5">
        <span className="min-w-0 flex-1 truncate font-medium" title={a.name}>{a.name || 'Untitled build'}</span>
        {latest && <span className="shrink-0 rounded bg-primary/10 px-1.5 text-[10px] font-semibold leading-4 text-primary dark:text-accent-foreground">Latest</span>}
      </div>
      <div className="mt-0.5 flex items-start gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-1.5 gap-y-0.5 pt-[3px] text-[11px] text-muted-foreground">
          <span className="uppercase">{a.kind}</span>
          {a.platform && <><span aria-hidden>·</span><span>{a.platform}</span></>}
          {a.size_bytes ? <><span aria-hidden>·</span><span>{formatBytes(a.size_bytes)}</span></> : null}
          {a.upload_state !== 'ready' && <StatusPill status={a.upload_state} />}
          <span aria-hidden>·</span>
          <span>{a.download_count} download{a.download_count === 1 ? '' : 's'}</span>
          {a.uploaded_by && <><span aria-hidden>·</span><span>{a.uploaded_by}</span></>}
        </div>
        <div className="-mr-1 flex shrink-0 items-center">
          <a href={`${API_URL}${a.download_url}`} target="_blank" rel="noopener noreferrer" className={iconBtn} title="Download" aria-label={`Download ${a.name}`}>
            <Download aria-hidden className="h-3.5 w-3.5" />
          </a>
          <button type="button" className={iconBtn} title="Copy link" aria-label={`Copy link to ${a.name}`} onClick={() => copyLink(a)}>
            <Link2 aria-hidden className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            className={iconBtn}
            disabled={busyId === a.id}
            onClick={() => togglePublic(a)}
            title={a.is_public ? 'Public — click to make private' : 'Private — click to make public'}
            aria-label={a.is_public ? `Make ${a.name} private` : `Make ${a.name} public`}
          >
            {a.is_public ? <Globe aria-hidden className="h-3.5 w-3.5 text-green-600" /> : <Lock aria-hidden className="h-3.5 w-3.5" />}
          </button>
          <button type="button" className={cn(iconBtn, 'hover:text-red-600')} disabled={busyId === a.id} onClick={() => remove(a)} title="Delete" aria-label={`Delete ${a.name}`}>
            <Trash2 aria-hidden className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );

  // The latest build, then the older ones (collapsed) — shared by both layouts. A function, so it
  // only renders once there are assets.
  const renderAssetList = () => (
    <div className="space-y-2">
      {/* Latest build (default). */}
      <div className="divide-y divide-border rounded-md border border-border">
        {(compact ? renderCompactRow : renderRow)(assets[0], true)}
      </div>
      {/* Older builds — full history, collapsed by default. */}
      {assets.length > 1 && (
        <div>
          <button
            type="button"
            className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => setShowHistory((v) => !v)}
          >
            {showHistory ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
            Build history ({assets.length - 1})
          </button>
          {showHistory && (
            <div className="mt-1 divide-y divide-border rounded-md border border-border">
              {assets.slice(1).map((a) => (compact ? renderCompactRow : renderRow)(a, false))}
            </div>
          )}
        </div>
      )}
    </div>
  );

  if (compact) {
    return (
      <section>
        <div className="flex h-8 items-center gap-2.5">
          <Package aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
          <h3 className="min-w-0 flex-1 truncate text-[13px] font-medium text-foreground" title="Upload an APK, build, or binary to attach it here.">
            Artifacts
          </h3>
          <span className="shrink-0 text-[12px] tabular-nums text-muted-foreground">{isLoading ? '…' : assets.length}</span>
          <input
            ref={fileInputRef}
            type="file"
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
          <button
            type="button"
            aria-label="Upload artifact"
            title="Upload artifact"
            disabled={uploading}
            onClick={() => fileInputRef.current?.click()}
            className="grid h-6 w-6 shrink-0 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
          >
            {uploading ? <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" /> : <Upload aria-hidden className="h-4 w-4" />}
          </button>
        </div>
        {(uploading || (!isLoading && assets.length > 0)) && (
          <div className="space-y-2 pb-2 pl-[26px]">
            {uploading && <Progress value={progress} className="h-1.5" />}
            {!isLoading && assets.length > 0 && renderAssetList()}
          </div>
        )}
        {dialogs}
      </section>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <Package className="h-4 w-4" /> Artifacts {assets.length > 0 && `(${assets.length})`}
        </h3>
        <input
          ref={fileInputRef}
          type="file"
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        <Button size="sm" variant="outline" disabled={uploading} onClick={() => fileInputRef.current?.click()}>
          {uploading ? <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" /> : <Upload className="mr-1.5 h-3.5 w-3.5" />}
          {uploading ? 'Uploading…' : 'Upload artifact'}
        </Button>
      </div>

      {uploading && <Progress value={progress} className="h-1.5" />}

      {isLoading ? (
        <p className="text-xs text-muted-foreground">Loading artifacts…</p>
      ) : assets.length === 0 ? (
        <p className="rounded-md border border-dashed px-4 py-6 text-center text-xs text-muted-foreground">
          No artifacts yet. Upload an APK, build, or binary to attach it here.
        </p>
      ) : (
        renderAssetList()
      )}
      {dialogs}
    </div>
  );
}
