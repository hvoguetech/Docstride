'use client';

/**
 * Generate app (atlas #590/#591) — the Lovable-style greenfield flow: a prompt scaffolds a NEW
 * Vite+React+Supabase app in a Freestyle VM and boots a live preview (pooled dev Supabase injected).
 * Workspace-scoped, no source repo. POST /studio/workspaces/{slug}/generate-app → a `preview` run;
 * poll GET /studio/preview/{run_id} for the live preview_url (same endpoint the repo preview uses).
 */

import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { ExternalLink, Loader2, RefreshCw, Rocket } from 'lucide-react';

interface PreviewStatus {
  run_id: string; status: string; preview_url: string | null; outcome?: string | null;
}

export function GenerateAppPane({ workspaceSlug, initialPrompt = '' }: {
  workspaceSlug: string; initialPrompt?: string;
}) {
  const [prompt, setPrompt] = useState(initialPrompt);
  const [runId, setRunId] = useState<string | null>(null);
  const [status, setStatus] = useState<PreviewStatus | null>(null);
  const [launching, setLaunching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => () => { if (pollRef.current) clearInterval(pollRef.current); }, []);
  useEffect(() => { setPrompt(initialPrompt); }, [initialPrompt]);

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

  async function generate() {
    if (!workspaceSlug) { setError('Pick a workspace first'); return; }
    if (!prompt.trim()) { setError('Describe the app you want to build'); return; }
    setLaunching(true); setError(null); setStatus(null); setRunId(null);
    try {
      const res = await apiFetch<{ run_id: string }>(
        `/studio/workspaces/${encodeURIComponent(workspaceSlug)}/generate-app`,
        { method: 'POST', body: JSON.stringify({ prompt }) },
      );
      setRunId(res.run_id);
      poll(res.run_id);
    } catch (e: any) {
      setError(e?.message || 'Could not start app generation');
    } finally {
      setLaunching(false);
    }
  }

  const url = status?.preview_url || null;
  const failed = status?.status === 'failed';

  // Compose (no run yet) → a prompt box. Running → spinner. Live → the preview iframe.
  if (!runId) {
    return (
      <div className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold flex items-center gap-2"><Rocket className="h-4 w-4" /> Generate an app</h2>
          <p className="text-sm text-muted-foreground">
            Describe what you want. Atlas scaffolds a Vite + React + Supabase app and boots a live preview you can iterate on.
          </p>
        </div>
        <textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          rows={4}
          placeholder="e.g. A todo app with sign-in, where each user sees only their own tasks"
          className="w-full rounded-md border bg-background p-3 text-sm"
        />
        <div className="flex items-center gap-2">
          <Button onClick={generate} disabled={launching}>
            {launching ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Rocket className="h-4 w-4 mr-1" />}
            Generate app
          </Button>
          <span className="text-xs text-muted-foreground">Stack: Vite + React + Supabase</span>
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-base font-semibold flex items-center gap-2"><Rocket className="h-4 w-4" /> Your app</h2>
        {url && (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setIframeKey((k) => k + 1)}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" />Refresh
            </Button>
            <a href={url} target="_blank" rel="noreferrer">
              <Button size="sm" variant="outline"><ExternalLink className="h-3.5 w-3.5 mr-1" />Open</Button>
            </a>
          </div>
        )}
      </div>
      {!url ? (
        <div className="flex items-center gap-2 text-sm text-muted-foreground py-16 justify-center">
          {failed ? (
            <span className="text-destructive">{status?.outcome || 'App generation failed'}</span>
          ) : (
            <><Loader2 className="h-4 w-4 animate-spin" /><span>Scaffolding your app + booting the preview… (first boot can take a minute)</span></>
          )}
        </div>
      ) : (
        <iframe key={iframeKey} src={url}
                className="w-full h-[70vh] rounded-md border bg-white" title="Generated app preview" />
      )}
      {error && <p className="text-sm text-destructive">{error}</p>}
    </div>
  );
}
