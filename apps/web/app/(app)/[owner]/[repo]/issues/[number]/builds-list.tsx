'use client';

/*
 * Builds & reports (docs/agent-loop-plan.md, step 4) — the top of the Files card: each build or report a
 * round produced, with where it came from (round, built from which commit / PR, by whom), its size and
 * sha256, who read it, and what tested it (the latest check per kind). A newer build of the same kind
 * marks the older one superseded. Downloads go through the API so each fetch is logged as a read.
 */

import { useState } from 'react';
import { toast } from 'sonner';
import { Check, Download, ExternalLink, FileText, Globe, Image as ImageIcon, Loader2, Package, ScrollText, Smartphone, X } from 'lucide-react';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { ago } from './types';

export interface BuildView {
  id: string;
  kind: string;
  kind_label: string;
  name: string | null;
  label: string | null;
  url: string | null;
  is_file: boolean;
  size_bytes: number | null;
  build_number: number | null;
  round: number | null;
  phase: string | null;
  status: 'ready' | 'superseded' | 'rejected';
  built_from: { commit?: string | null; pr?: number | null; inputs?: { files: number; specs: number } | null };
  produced_by: { username: string; type: 'human' | 'agent' } | null;
  sha256: string | null;
  read_by: string[];
  checks: { id: string; kind: string; kind_label: string; status: 'pass' | 'fail' | 'error' | 'skipped'; by: string | null; at: string | null }[];
  created_at: string | null;
  download_path: string | null;
}

const ICON: Record<string, typeof Package> = {
  apk: Smartphone, aab: Smartphone, ipa: Smartphone, image: Package, preview_url: Globe,
  test_report: FileText, screenshot: ImageIcon, log: ScrollText,
};
const CHECK_TONE: Record<string, string> = {
  pass: 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300',
  fail: 'bg-red-50 text-red-800 dark:bg-red-950/40 dark:text-red-300',
  error: 'bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300',
  skipped: 'bg-muted text-foreground/75',
};
// Build numbers mean something for built binaries, not for a preview link or a report.
const NUMBERED = new Set(['apk', 'aab', 'ipa', 'image', 'binary', 'archive', 'other']);
const tag = 'inline-flex h-5 shrink-0 items-center rounded-md bg-muted px-1.5 text-[11px] font-medium text-foreground/80';

function size(n: number | null) {
  if (n == null) return null;
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function BuildsList({ owner, repo, issueNumber, builds, onRead }: {
  owner: string; repo: string; issueNumber: number; builds: BuildView[]; onRead?: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/builds`;

  const download = async (b: BuildView) => {
    setBusy(b.id);
    try {
      // The read is logged; a presigned link when the store has one, else stream through the API.
      const r = await apiFetch<{ download_url: string | null }>(`${base}/${b.id}`);
      if (r.download_url) {
        window.open(r.download_url, '_blank', 'noopener');
      } else if (b.download_path) {
        const res = await fetch(`${API_URL}/api/v1${b.download_path}`, { headers: { Authorization: `Bearer ${getToken()}` } });
        if (!res.ok) throw new Error(`Download failed (${res.status})`);
        const href = URL.createObjectURL(await res.blob());
        const a = document.createElement('a');
        a.href = href;
        a.download = b.name || 'build';
        a.click();
        setTimeout(() => URL.revokeObjectURL(href), 10_000);
      }
      onRead?.();
    } catch (e: any) {
      toast.error(e?.message || 'Could not download the build');
    } finally { setBusy(null); }
  };

  return (
    <ul aria-label="Builds and reports" className="divide-y rounded-md border">
      {builds.map((b) => {
        const Icon = ICON[b.kind] ?? Package;
        const old = b.status !== 'ready';
        const from = b.built_from?.commit ? b.built_from.commit.slice(0, 7) : null;
        const what = `${b.name ?? b.kind_label}${b.build_number && NUMBERED.has(b.kind) ? ` build #${b.build_number}` : ''}`;
        return (
          <li key={b.id} className="flex items-start gap-3 px-3 py-2.5">
            <span aria-hidden className={cn('grid h-7 w-7 shrink-0 place-items-center rounded-md',
              old ? 'bg-muted text-muted-foreground' : 'bg-sky-50 text-sky-800 dark:bg-sky-950/50 dark:text-sky-300')}>
              <Icon className="h-4 w-4" />
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                <span className={cn('truncate text-[13px] font-semibold', old && 'text-foreground/70 line-through decoration-foreground/30')}>{b.name ?? b.kind_label}</span>
                <span className={tag}>{b.kind_label}</span>
                {b.build_number && NUMBERED.has(b.kind) && <span className={tag}>build #{b.build_number}</span>}
                {b.round && <span className={tag}>round {b.round}</span>}
                {old && <span className={tag}>{b.status}</span>}
                {b.checks.map((c) => (
                  <span key={c.id} className={cn('inline-flex h-5 shrink-0 items-center gap-1 rounded-full px-2 text-[11px] font-semibold', CHECK_TONE[c.status] ?? 'bg-muted')}
                    title={`${c.kind_label} ${c.status}${c.by ? ` · ${c.by}` : ''}${c.at ? ` · ${ago(c.at)}` : ''}`}>
                    {c.status === 'pass' ? <Check aria-hidden className="h-3 w-3" /> : c.status === 'fail' ? <X aria-hidden className="h-3 w-3" /> : null}
                    {c.kind_label} {c.status}
                  </span>
                ))}
              </div>
              <p className="mt-0.5 text-[12px] leading-[17px] text-muted-foreground">
                {from ? <>Built from <span className="font-mono text-[11.5px]">{from}</span>{b.built_from.pr ? ` (PR #${b.built_from.pr})` : ''} by </> : 'By '}
                {b.produced_by?.username ?? 'unknown'} {ago(b.created_at)}
                {size(b.size_bytes) && <> · {size(b.size_bytes)}</>}
                {b.sha256 && <> · sha256 <span className="font-mono text-[11.5px]" title={b.sha256}>{b.sha256.slice(0, 4)}…{b.sha256.slice(-4)}</span></>}
                {b.read_by.length > 0 && <> · read by {b.read_by.join(', ')}</>}
              </p>
            </div>
            {b.is_file ? (
              <button type="button" onClick={() => download(b)} disabled={busy === b.id} aria-label={`Download ${what}`}
                className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-[12.5px] font-medium text-foreground/80 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60">
                {busy === b.id ? <Loader2 aria-hidden className="h-3.5 w-3.5 animate-spin" /> : <Download aria-hidden className="h-3.5 w-3.5" />} Download
              </button>
            ) : b.url ? (
              <a href={b.url} target="_blank" rel="noreferrer" aria-label={`Open ${what} (opens in a new tab)`} onClick={() => { void apiFetch(`${base}/${b.id}`).catch(() => {}); }}
                className="inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md px-2 text-[12.5px] font-medium text-foreground/80 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring">
                <ExternalLink aria-hidden className="h-3.5 w-3.5" /> Open
              </a>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}
