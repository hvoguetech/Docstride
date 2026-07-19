'use client';

/**
 * Attach-existing-repo builder (atlas #309, epic #302). The one place to: connect this project's
 * GitHub repo → scan it → review the detected run recipe → build a live preview → promote to a PR.
 *
 * Backend is flag-gated (BUILDER_ATTACH_REPO_ENABLED); when off, the endpoints 404 and this UI shows
 * a "not enabled" note. Public repos work with no token; private repos use the GitHub App install.
 */

import { useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  ExternalLink, Loader2, RefreshCw, GitPullRequest, Search, Rocket, AlertTriangle, CheckCircle2,
} from 'lucide-react';

interface RunRecipe {
  project_type: string;
  runtimes: string[];
  subdir: string;
  package_manager: string | null;
  install: string | null;
  build: string | null;
  dev: string | null;
  port: number;
  env: { required: string[] };
  database: { needed: boolean; provider: string | null; migrate: string | null };
  confidence: number;
  notes: string[];
}

type Phase = 'idle' | 'scanning' | 'detected' | 'building' | 'live' | 'error';

export function AttachRepo({ owner, repo }: { owner: string; repo: string }) {
  const [phase, setPhase] = useState<Phase>('idle');
  const [recipe, setRecipe] = useState<RunRecipe | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [promoting, setPromoting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);

  const disabledHint = (e: any) =>
    e?.status === 404 ? 'Builder mode is not enabled for this deployment.' : e?.message || 'Request failed';

  async function scan() {
    setPhase('scanning'); setError(null); setRecipe(null); setPreviewUrl(null); setPrUrl(null);
    try {
      const res = await apiFetch<{ recipe: RunRecipe }>('/builder/connect', {
        method: 'POST', body: JSON.stringify({ owner, repo }),
      });
      setRecipe(res.recipe); setPhase('detected');
    } catch (e: any) {
      setError(disabledHint(e)); setPhase('error');
    }
  }

  async function build() {
    setPhase('building'); setError(null);
    try {
      const res = await apiFetch<{ preview_url: string }>('/builder/preview', {
        method: 'POST', body: JSON.stringify({ owner, repo }),
      });
      setPreviewUrl(res.preview_url); setPhase('live');
    } catch (e: any) {
      setError(disabledHint(e)); setPhase('detected');
    }
  }

  async function promote() {
    setPromoting(true); setError(null);
    try {
      const res = await apiFetch<{ pr_url: string | null; branch: string }>('/builder/promote', {
        method: 'POST', body: JSON.stringify({ owner, repo }),
      });
      setPrUrl(res.pr_url);
    } catch (e: any) {
      setError(disabledHint(e));
    } finally {
      setPromoting(false);
    }
  }

  const confidencePct = recipe ? Math.round(recipe.confidence * 100) : 0;
  const lowConfidence = recipe && recipe.confidence < 0.6;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle className="text-base">Attach existing repo</CardTitle>
        {previewUrl && (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setIframeKey((k) => k + 1)}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" />Refresh
            </Button>
            <a href={previewUrl} target="_blank" rel="noreferrer">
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

      <CardContent className="space-y-4">
        {/* Step 1 — scan */}
        {(phase === 'idle' || phase === 'scanning' || phase === 'error') && (
          <div className="py-8 flex flex-col items-center gap-3">
            <p className="text-sm text-muted-foreground text-center max-w-md">
              Scan <span className="font-mono">{owner}/{repo}</span>’s connected GitHub repository to
              detect how to build and run it, then spin up a live preview.
            </p>
            <Button onClick={scan} disabled={phase === 'scanning'}>
              {phase === 'scanning' ? <Loader2 className="h-4 w-4 mr-1 animate-spin" />
                                    : <Search className="h-4 w-4 mr-1" />}
              Scan repository
            </Button>
          </div>
        )}

        {/* Step 2 — detected recipe (the confirm gate) */}
        {recipe && (phase === 'detected' || phase === 'building' || phase === 'live') && (
          <div className="rounded-md border p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-medium">
                {lowConfidence ? <AlertTriangle className="h-4 w-4 text-amber-500" />
                               : <CheckCircle2 className="h-4 w-4 text-green-600" />}
                Detected: {recipe.project_type}
              </div>
              <span className={`text-xs ${lowConfidence ? 'text-amber-600' : 'text-muted-foreground'}`}>
                {confidencePct}% confidence
              </span>
            </div>
            <dl className="grid grid-cols-[110px_1fr] gap-x-3 gap-y-1 text-sm">
              {recipe.runtimes?.length ? (<><dt className="text-muted-foreground">runtimes</dt><dd className="font-mono text-xs">{recipe.runtimes.join(', ')}</dd></>) : null}
              {recipe.subdir && recipe.subdir !== '.' ? (<><dt className="text-muted-foreground">app dir</dt><dd className="font-mono text-xs">{recipe.subdir}</dd></>) : null}
              <dt className="text-muted-foreground">install</dt><dd className="font-mono text-xs">{recipe.install || '—'}</dd>
              {recipe.build ? (<><dt className="text-muted-foreground">build</dt><dd className="font-mono text-xs">{recipe.build}</dd></>) : null}
              <dt className="text-muted-foreground">dev</dt><dd className="font-mono text-xs">{recipe.dev || '—'}</dd>
              <dt className="text-muted-foreground">port</dt><dd className="font-mono text-xs">{recipe.port}</dd>
            </dl>

            {recipe.env?.required?.length ? (
              <div className="text-xs">
                <span className="text-amber-600 font-medium">Needs env: </span>
                {recipe.env.required.map((k) => (
                  <span key={k} className="font-mono bg-amber-50 text-amber-800 rounded px-1 mr-1">{k}</span>
                ))}
                <span className="text-muted-foreground"> — supply these for a fully-working preview.</span>
              </div>
            ) : null}

            {recipe.notes?.length ? (
              <ul className="text-xs text-muted-foreground list-disc pl-4 space-y-0.5">
                {recipe.notes.map((n, i) => <li key={i}>{n}</li>)}
              </ul>
            ) : null}

            {phase === 'detected' && (
              <Button onClick={build} className="mt-1">
                <Rocket className="h-4 w-4 mr-1" />Build preview
              </Button>
            )}
          </div>
        )}

        {/* Step 3 — live preview */}
        {phase === 'building' && (
          <div className="flex items-center gap-2 text-sm text-muted-foreground py-8 justify-center">
            <Loader2 className="h-4 w-4 animate-spin" /><span>Provisioning preview…</span>
          </div>
        )}
        {phase === 'live' && previewUrl && (
          <>
            <p className="text-xs text-muted-foreground">
              The VM clones, installs, and starts the dev server — first load can take a couple minutes.
              Use Refresh once it’s up.
            </p>
            <iframe key={iframeKey} src={previewUrl}
                    className="w-full h-[65vh] rounded-md border bg-white" title="Live preview" />
          </>
        )}

        {prUrl && (
          <p className="text-sm">Promoted →{' '}
            <a className="underline" href={prUrl} target="_blank" rel="noreferrer">{prUrl}</a></p>
        )}
        {error && <p className="text-sm text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}
