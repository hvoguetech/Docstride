'use client';

/**
 * Attach-existing-repo builder (atlas #309/#302). The one place to: CHOOSE a GitHub repo to attach
 * (pick from the App-installed repos, or paste an owner/repo · URL) → scan it → review the detected
 * run recipe (the confirm gate) → build a live preview → promote to a PR.
 *
 * Backend is flag-gated (BUILDER_ATTACH_REPO_ENABLED); when off the endpoints 404 and this shows a
 * "not enabled" note. Public repos work with no token; private repos use the GitHub App install.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  ExternalLink, Loader2, RefreshCw, GitPullRequest, Search, Rocket, AlertTriangle, CheckCircle2, Github,
} from 'lucide-react';

interface RunRecipe {
  project_type: string; runtimes: string[]; subdir: string; package_manager: string | null;
  install: string | null; build: string | null; dev: string | null; port: number;
  env: { required: string[] }; database: { needed: boolean; provider: string | null; migrate: string | null };
  confidence: number; notes: string[];
}
interface InstalledRepo { full_name: string; private: boolean; default_branch: string | null; html_url: string | null }

type Phase = 'attach' | 'detected' | 'building' | 'live';

export function AttachRepo({ owner, repo, initialGithub }: { owner: string; repo: string; initialGithub?: string }) {
  const [phase, setPhase] = useState<Phase>('attach');
  const [busy, setBusy] = useState(false);
  const [installed, setInstalled] = useState<InstalledRepo[]>([]);
  const [installLoaded, setInstallLoaded] = useState(false);
  const [selected, setSelected] = useState('');
  const [pasted, setPasted] = useState('');
  const [recipe, setRecipe] = useState<RunRecipe | null>(null);
  const [attachedName, setAttachedName] = useState<string | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [prUrl, setPrUrl] = useState<string | null>(null);
  const [promoting, setPromoting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [iframeKey, setIframeKey] = useState(0);
  const [envValues, setEnvValues] = useState<Record<string, string>>({});
  const [envSetKeys, setEnvSetKeys] = useState<string[]>([]);
  const [envSaving, setEnvSaving] = useState(false);

  // Which env keys are already saved for this repo (names only — values never leave the server).
  useEffect(() => {
    if (!recipe?.env?.required?.length || !owner || !repo) { setEnvSetKeys([]); return; }
    let cancelled = false;
    apiFetch<{ keys: string[] }>(`/builder/env?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`)
      .then((r) => { if (!cancelled) setEnvSetKeys(r.keys || []); })
      .catch(() => { if (!cancelled) setEnvSetKeys([]); });
    return () => { cancelled = true; };
  }, [recipe, owner, repo]);

  async function saveEnv() {
    const values: Record<string, string> = {};
    for (const [k, v] of Object.entries(envValues)) if (v.trim()) values[k] = v;
    if (!Object.keys(values).length) return;
    setEnvSaving(true); setError(null);
    try {
      const r = await apiFetch<{ keys: string[] }>('/builder/env', {
        method: 'POST', body: JSON.stringify({ owner, repo, values }),
      });
      setEnvSetKeys(r.keys || []);
      setEnvValues({});
    } catch (e: any) {
      setError(e?.message || 'Could not save env');
    } finally {
      setEnvSaving(false);
    }
  }

  const hint = (e: any) => (e?.status === 404 ? 'Builder mode is not enabled for this deployment.' : e?.message || 'Request failed');

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await apiFetch<{ installed: boolean; repos: InstalledRepo[] }>(
          `/builder/installed-repos?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`);
        if (!cancelled) { setInstalled(res.repos || []); setInstallLoaded(true); }
      } catch (e: any) {
        if (!cancelled) { setInstallLoaded(true); if (e?.status === 404) setError(hint(e)); }
      }
    })();
    return () => { cancelled = true; };
  }, [owner, repo]);

  // When the chat composer hands us a repo (initialGithub), pre-fill + auto-attach.
  useEffect(() => {
    const g = (initialGithub || '').trim();
    if (g) { setPasted(g); setPhase('attach'); attach(g); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialGithub, owner, repo]);

  async function attach(targetArg?: string) {
    const target = (targetArg || selected || pasted).trim();
    if (!target) { setError('Pick a repo or paste an owner/repo or GitHub URL.'); return; }
    setBusy(true); setError(null); setRecipe(null); setPreviewUrl(null); setPrUrl(null);
    try {
      const res = await apiFetch<{ recipe: RunRecipe; github_full_name: string }>('/builder/attach', {
        method: 'POST', body: JSON.stringify({ owner, repo, github_full_name: target }),
      });
      setRecipe(res.recipe); setAttachedName(res.github_full_name); setPhase('detected');
    } catch (e: any) {
      setError(hint(e));
    } finally {
      setBusy(false);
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
      setError(hint(e)); setPhase('detected');
    }
  }

  async function promote() {
    setPromoting(true); setError(null);
    try {
      const res = await apiFetch<{ pr_url: string | null }>('/builder/promote', {
        method: 'POST', body: JSON.stringify({ owner, repo }),
      });
      setPrUrl(res.pr_url);
    } catch (e: any) {
      setError(hint(e));
    } finally {
      setPromoting(false);
    }
  }

  const confidencePct = recipe ? Math.round(recipe.confidence * 100) : 0;
  const lowConfidence = recipe && recipe.confidence < 0.6;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle className="text-base">
          Attach a repo{attachedName ? <span className="text-muted-foreground font-normal"> · {attachedName}</span> : null}
        </CardTitle>
        {previewUrl && (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setIframeKey((k) => k + 1)}>
              <RefreshCw className="h-3.5 w-3.5 mr-1" />Refresh
            </Button>
            <a href={previewUrl} target="_blank" rel="noreferrer">
              <Button size="sm" variant="outline"><ExternalLink className="h-3.5 w-3.5 mr-1" />Open</Button>
            </a>
            <Button size="sm" onClick={promote} disabled={promoting}>
              {promoting ? <Loader2 className="h-3.5 w-3.5 mr-1 animate-spin" /> : <GitPullRequest className="h-3.5 w-3.5 mr-1" />}
              Promote to PR
            </Button>
          </div>
        )}
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Step 1 — choose a repo to attach */}
        {phase === 'attach' && (
          <div className="space-y-3">
            {installed.length > 0 && (
              <label className="block text-sm space-y-1">
                <span className="text-muted-foreground">Pick an installed repository</span>
                <select
                  className="w-full rounded-md border bg-background px-3 py-2 text-sm"
                  value={selected}
                  onChange={(e) => { setSelected(e.target.value); setPasted(''); }}
                >
                  <option value="">Select a repo…</option>
                  {installed.map((r) => (
                    <option key={r.full_name} value={r.full_name}>
                      {r.full_name}{r.private ? ' 🔒' : ''}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <label className="block text-sm space-y-1">
              <span className="text-muted-foreground">
                {installed.length > 0 ? 'Or paste an owner/repo or GitHub URL' : 'Paste an owner/repo or GitHub URL'}
              </span>
              <input
                className="w-full rounded-md border bg-background px-3 py-2 text-sm font-mono"
                placeholder="freestyle-sh/freestyle-next"
                value={pasted}
                onChange={(e) => { setPasted(e.target.value); setSelected(''); }}
              />
            </label>

            {installLoaded && installed.length === 0 && (
              <p className="text-xs text-muted-foreground flex items-center gap-1">
                <Github className="h-3.5 w-3.5" />
                No GitHub App install found for this workspace — paste a public repo, or install the app for private repos.
              </p>
            )}

            <Button onClick={() => attach()} disabled={busy || (!selected && !pasted.trim())}>
              {busy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Search className="h-4 w-4 mr-1" />}
              Attach &amp; scan
            </Button>
          </div>
        )}

        {/* Step 2 — detected recipe (confirm gate) */}
        {recipe && (phase === 'detected' || phase === 'building' || phase === 'live') && (
          <div className="rounded-md border p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-medium">
                {lowConfidence ? <AlertTriangle className="h-4 w-4 text-amber-500" /> : <CheckCircle2 className="h-4 w-4 text-green-600" />}
                Detected: {recipe.project_type}
              </div>
              <span className={`text-xs ${lowConfidence ? 'text-amber-600' : 'text-muted-foreground'}`}>{confidencePct}% confidence</span>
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
              <div className="space-y-1.5 rounded-md bg-amber-50/60 p-2 text-xs">
                <div className="font-medium text-amber-700">
                  Environment — supply these for a fully-working preview:
                </div>
                {recipe.env.required.map((k) => (
                  <div key={k} className="flex items-center gap-2">
                    <label className="flex w-44 shrink-0 items-center gap-1 font-mono text-[11px]">
                      {k}
                      {envSetKeys.includes(k) && <span className="text-green-600">✓</span>}
                    </label>
                    <input
                      type="password"
                      value={envValues[k] || ''}
                      onChange={(e) => setEnvValues((v) => ({ ...v, [k]: e.target.value }))}
                      placeholder={envSetKeys.includes(k) ? 'saved — blank keeps it' : 'value'}
                      className="min-w-0 flex-1 rounded border bg-background px-2 py-1 font-mono text-[11px]"
                    />
                  </div>
                ))}
                <div className="flex items-center gap-2 pt-0.5">
                  <Button size="sm" variant="outline" onClick={saveEnv}
                          disabled={envSaving || !Object.values(envValues).some((v) => v.trim())}>
                    {envSaving ? <Loader2 className="h-3 w-3 mr-1 animate-spin" /> : null}Save env
                  </Button>
                  <span className="text-[11px] text-muted-foreground">
                    DATABASE_URL is provisioned automatically (Neon); secrets are stored encrypted.
                  </span>
                </div>
              </div>
            ) : null}
            {recipe.notes?.length ? (
              <ul className="text-xs text-muted-foreground list-disc pl-4 space-y-0.5">{recipe.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>
            ) : null}
            {phase === 'detected' && (
              <div className="flex items-center gap-2">
                <Button onClick={build}><Rocket className="h-4 w-4 mr-1" />Build preview</Button>
                <Button variant="outline" onClick={() => { setPhase('attach'); setRecipe(null); }}>Change repo</Button>
              </div>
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
              The VM clones, installs, and starts the dev server — first load can take a couple minutes. Use Refresh once it’s up.
            </p>
            <iframe key={iframeKey} src={previewUrl} className="w-full h-[65vh] rounded-md border bg-white" title="Live preview" />
          </>
        )}

        {prUrl && (<p className="text-sm">Promoted →{' '}<a className="underline" href={prUrl} target="_blank" rel="noreferrer">{prUrl}</a></p>)}
        {error && <p className="text-sm text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}
