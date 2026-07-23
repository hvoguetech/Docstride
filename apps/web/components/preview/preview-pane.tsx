'use client';

/**
 * Build launcher (atlas #259) — the one place to choose the route and see the result.
 * Default: ⚡ Interactive (Freestyle live preview). Toggle: 🔒 Autonomous (E2B, isolated).
 * Calls POST /studio/build (the router decides); the router falls back to autonomous when the
 * preview route isn't configured, and the UI reflects what actually happened.
 * Interactive → embed the live preview iframe + Promote-to-PR. Autonomous → link to the run.
 */

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { ExternalLink, Loader2, RefreshCw, GitPullRequest, Play, Zap, Lock } from 'lucide-react';

type Mode = 'interactive' | 'autonomous';

interface BuildResult { route: string; run_id: string; stream_url: string }
interface PreviewStatus {
  run_id: string; status: string; preview_url: string | null; document_id: string | null; outcome: string | null;
}

export function PreviewPane({ owner, repo, documentId, prompt }: {
  owner: string; repo: string; documentId?: string; prompt?: string;
}) {
  const [mode, setMode] = useState<Mode>('interactive');
  const [result, setResult] = useState<BuildResult | null>(null);
  const [status, setStatus] = useState<PreviewStatus | null>(null);
  const [launching, setLaunching] = useState(false);
  const [promoting, setPromoting] = useState(false);
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current); }, []);

  function poll(id: string) {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      try {
        const s = await apiFetch<PreviewStatus>(`/studio/preview/${id}`);
        setStatus(s);
        if (s.preview_url || ['completed', 'failed', 'aborted'].includes(s.status)) {
          if (pollRef.current) clearInterval(pollRef.current);
        }
      } catch { /* transient — keep polling */ }
    }, 2500);
  }

  async function launch() {
    setLaunching(true); setError(null); setResult(null); setStatus(null); setPrUrl(null);
    try {
      const res = await apiFetch<BuildResult>('/studio/build', {
        method: 'POST',
        body: JSON.stringify({ owner, repo, prompt, document_id: documentId, mode }),
      });
      setResult(res);
      if (res.route === 'preview') poll(res.run_id);
    } catch (e: any) {
      setError(e?.message || 'Could not start the build');
    } finally {
      setLaunching(false);
    }
  }

  async function promote() {
    if (!result) return;
    setPromoting(true); setError(null);
    try {
      const res = await apiFetch<{ pr_url: string | null; branch: string }>(
        `/studio/preview/${result.run_id}/promote`, { method: 'POST', body: JSON.stringify({}) });
      setPrUrl(res.pr_url || null);
    } catch (e: any) {
      setError(e?.message || 'Promote failed');
    } finally {
      setPromoting(false);
    }
  }

  const url = status?.preview_url || null;
  const fellBack = result && mode === 'interactive' && result.route !== 'preview';

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle className="text-base">Build</CardTitle>
        {url && (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setIframeKey((k) => k + 1)}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" />Refresh
            </Button>
            <a href={url} target="_blank" rel="noreferrer">
              <Button size="sm" variant="outline"><ExternalLink className="h-3.5 w-3.5 mr-1" />Open</Button>
            </a>
            <Button size="sm" onClick={promote} disabled={promoting}>
              {promoting ? <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" />
                         : <GitPullRequest className="h-3.5 w-3.5 mr-1" />}
              Promote to PR
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent>
        {!result ? (
          <div className="py-10 flex flex-col items-center gap-3">
            {/* Mode toggle — interactive is the default */}
            <div className="inline-flex rounded-md border p-0.5">
              <button
                onClick={() => setMode('interactive')}
                className={`px-3 py-1.5 text-sm rounded ${mode === 'interactive' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'}`}
              ><Zap className="h-3.5 w-3.5 inline mr-1" />Interactive (live preview)</button>
              <button
                onClick={() => setMode('autonomous')}
                className={`px-3 py-1.5 text-sm rounded ${mode === 'autonomous' ? 'bg-primary text-primary-foreground' : 'text-muted-foreground'}`}
              ><Lock className="h-3.5 w-3.5 inline mr-1" />Autonomous (isolated)</button>
            </div>
            <p className="text-xs text-muted-foreground text-center max-w-md">
              {mode === 'interactive'
                ? 'Freestyle env + Neon branch → watch the app run live and iterate. Falls back to autonomous if not configured.'
                : 'E2B microVM → implements against the spec, verify by tests. Governed + isolated.'}
            </p>
            <Button onClick={launch} disabled={launching}>
              {launching ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Play className="h-4 w-4 mr-1" />}
              Build
            </Button>
          </div>
        ) : result.route === 'preview' ? (
          !url ? (
            <div className="flex items-center gap-2 text-sm text-muted-foreground py-12 justify-center">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>{status?.status === 'failed' ? (status.outcome || 'Preview failed') : 'Provisioning preview…'}</span>
            </div>
          ) : (
            <iframe key={iframeKey} src={url}
                    className="w-full h-[70vh] rounded-md border bg-white" title="Live preview" />
          )
        ) : (
          <div className="py-10 text-center space-y-2">
            {fellBack && <p className="text-xs text-amber-600">Interactive isn’t configured — ran autonomously.</p>}
            <p className="text-sm">Autonomous run started (isolated, E2B).</p>
            <Link className="underline text-sm" href={`/${owner}/${repo}/runs/${result.run_id}`}>Open the run →</Link>
          </div>
        )}
        {prUrl && (
          <p className="text-sm mt-2">Promoted →{' '}
            <a className="underline" href={prUrl} target="_blank" rel="noreferrer">{prUrl}</a></p>
        )}
        {error && <p className="text-sm text-destructive mt-2">{error}</p>}
      </CardContent>
    </Card>
  );
}
