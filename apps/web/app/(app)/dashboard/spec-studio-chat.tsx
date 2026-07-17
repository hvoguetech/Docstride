'use client';

/**
 * Spec Studio — a Lovable-style box on the dashboard. Type an idea to GENERATE a spec, or
 * UPLOAD one, pick (or create) the target project, and it invokes the orchestrator: a background
 * run through the RunEngine port whose live timeline streams right here.
 *
 * - Generate → POST /studio/specs/generate → a `spec_writer` run drafts the spec (streamed).
 * - Upload   → POST /studio/specs/upload   → a `spec_planner` run decomposes it (streamed).
 * Both return {run_id, stream_url, document_id, spec_url}; we subscribe to the run's SSE
 * (GET /runs/{id}/stream?token=…, the same auth pattern the run inspector uses) and render the
 * reasoning/answer deltas until run_completed, then link through to the spec and the run.
 */

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { apiFetch, API_URL, getToken } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Sparkles, Upload, Loader2, FileText, Activity, Plus } from 'lucide-react';

interface Repo {
  id?: string;
  name: string;
  workspace_id?: string | null;
  owner?: { username: string } | null;
}

interface LaunchResponse {
  run_id: string;
  status: string;
  stream_url: string;
  document_id: string;
  spec_url: string;
}

type Launch = LaunchResponse & { owner: string; repo: string };

export function SpecStudioChat({ repos: initialRepos }: { repos: Repo[] }) {
  const [repos, setRepos] = useState<Repo[]>(initialRepos);
  useEffect(() => { setRepos(initialRepos); }, [initialRepos]);

  // Only repos we can resolve an owner for can host a spec.
  const usable = repos.filter((r) => r.owner?.username);
  const [target, setTarget] = useState<string>(''); // "owner/name"
  useEffect(() => {
    if (!target && usable.length) setTarget(`${usable[0].owner!.username}/${usable[0].name}`);
  }, [usable, target]);

  const [prompt, setPrompt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Inline "create new project".
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');

  // Live run state.
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [thinking, setThinking] = useState('');
  const [output, setOutput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [done, setDone] = useState(false);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => () => esRef.current?.close(), []);

  const splitTarget = () => {
    const [owner, ...rest] = target.split('/');
    return { owner, repo: rest.join('/') };
  };

  async function createProject() {
    const name = newName.trim();
    if (!name) return;
    setError(null);
    try {
      await apiFetch('/repos', { method: 'POST', body: JSON.stringify({ name, visibility: 'private' }) });
      const res = await apiFetch<{ repositories: Repo[] }>('/repos');
      const next = res.repositories || [];
      setRepos(next);
      const made = next.find((r) => r.name === name && r.owner?.username);
      if (made) setTarget(`${made.owner!.username}/${made.name}`);
      setCreating(false);
      setNewName('');
    } catch (e: any) {
      setError(e?.message || 'Could not create the project');
    }
  }

  function startStream(l: Launch) {
    esRef.current?.close();
    setThinking(''); setOutput(''); setDone(false);
    const token = getToken();
    const url = new URL(`${API_URL}/api/v1/runs/${l.run_id}/stream`);
    if (token) url.searchParams.set('token', token);
    const es = new EventSource(url.toString());
    esRef.current = es;
    es.onopen = () => setStreaming(true);
    es.onmessage = (msg) => {
      let f: any;
      try { f = JSON.parse(msg.data); } catch { return; }
      if (f.type === 'connected') { setStreaming(true); return; }
      if (f.type === 'thinking_delta') { setThinking((t) => t + f.text); return; }
      if (f.type === 'text_delta') { setOutput((o) => o + f.text); return; }
      if (f.type === 'run_completed' || f.type === 'reconciled') {
        setStreaming(false); setDone(true); es.close();
        return;
      }
      // A persisted timeline row (message/thinking) — use its preview if we have no deltas yet.
      if (f.id && f.preview && f.type === 'message') setOutput((o) => o || f.preview);
    };
    es.onerror = () => setStreaming(false);
  }

  async function run(mode: 'generate' | 'upload', file?: File) {
    if (busy) return;
    const { owner, repo } = splitTarget();
    if (!owner || !repo) { setError('Pick or create a project first'); return; }
    if (mode === 'generate' && !prompt.trim()) { setError('Describe the spec you want'); return; }
    setBusy(true); setError(null); setLaunch(null);
    try {
      let res: LaunchResponse;
      if (mode === 'generate') {
        res = await apiFetch<LaunchResponse>('/studio/specs/generate', {
          method: 'POST', body: JSON.stringify({ owner, repo, prompt }),
        });
      } else {
        const fd = new FormData();
        fd.append('file', file!);
        fd.append('owner', owner);
        fd.append('repo', repo);
        const token = getToken();
        const r = await fetch(`${API_URL}/api/v1/studio/specs/upload`, {
          method: 'POST', headers: token ? { Authorization: `Bearer ${token}` } : {}, body: fd,
        });
        if (!r.ok) throw new Error((await r.json().catch(() => ({})))?.detail || `Upload failed (${r.status})`);
        res = await r.json();
      }
      const l = { ...res, owner, repo };
      setLaunch(l);
      startStream(l);
    } catch (e: any) {
      setError(e?.message || 'Something went wrong');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="border-primary/20">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-primary" /> Start with a spec
        </CardTitle>
        <p className="text-sm text-muted-foreground">
          Describe an idea to draft a spec, or upload one — then watch the orchestrator take it from there.
        </p>
      </CardHeader>
      <CardContent className="space-y-3">
        {/* Target project */}
        <div className="flex items-center gap-2 flex-wrap">
          <span className="text-sm text-muted-foreground">Project</span>
          {creating ? (
            <>
              <Input
                autoFocus value={newName} onChange={(e) => setNewName(e.target.value)}
                placeholder="new-project-name" className="h-8 w-56"
                onKeyDown={(e) => { if (e.key === 'Enter') createProject(); }}
              />
              <Button size="sm" onClick={createProject}>Create</Button>
              <Button size="sm" variant="ghost" onClick={() => { setCreating(false); setNewName(''); }}>Cancel</Button>
            </>
          ) : (
            <>
              <select
                value={target}
                onChange={(e) => setTarget(e.target.value)}
                className="h-8 rounded-md border bg-background px-2 text-sm"
              >
                {usable.length === 0 && <option value="">No projects yet</option>}
                {usable.map((r) => {
                  const key = `${r.owner!.username}/${r.name}`;
                  return <option key={key} value={key}>{key}</option>;
                })}
              </select>
              <Button size="sm" variant="outline" onClick={() => setCreating(true)}>
                <Plus className="h-3.5 w-3.5 mr-1" /> New
              </Button>
            </>
          )}
        </div>

        {/* Prompt */}
        <Textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder="e.g. A Slack integration that posts an alert to a channel when a run fails…"
          rows={3}
          disabled={busy}
          onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) run('generate'); }}
        />

        <div className="flex items-center gap-2">
          <Button onClick={() => run('generate')} disabled={busy || !target}>
            {busy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Sparkles className="h-4 w-4 mr-1" />}
            Generate spec
          </Button>
          <label className="inline-flex">
            <input
              type="file" className="hidden" accept=".md,.markdown,.txt,.html,.pdf,.docx"
              disabled={busy || !target}
              onChange={(e) => { const f = e.target.files?.[0]; if (f) run('upload', f); e.currentTarget.value = ''; }}
            />
            <Button asChild variant="outline" disabled={busy || !target}>
              <span><Upload className="h-4 w-4 mr-1" /> Upload spec</span>
            </Button>
          </label>
          <span className="text-xs text-muted-foreground ml-auto">⌘/Ctrl+Enter to generate</span>
        </div>

        {error && <p className="text-sm text-destructive">{error}</p>}

        {/* Live run */}
        {launch && (
          <div className="rounded-md border bg-muted/30 p-3 space-y-2">
            <div className="flex items-center gap-2 text-sm">
              {streaming
                ? <><Loader2 className="h-4 w-4 animate-spin text-primary" /> <span>Orchestrator running…</span></>
                : done
                  ? <><Activity className="h-4 w-4 text-green-600" /> <span>Done</span></>
                  : <span>Starting…</span>}
              <div className="ml-auto flex items-center gap-3 text-xs">
                <Link className="underline" href={`/${launch.owner}/${launch.repo}/docs/${launch.document_id}`}>
                  <FileText className="h-3.5 w-3.5 inline mr-1" />Open spec
                </Link>
                <Link className="underline" href={`/${launch.owner}/${launch.repo}/runs/${launch.run_id}`}>
                  Open run
                </Link>
              </div>
            </div>
            {thinking && (
              <details className="text-xs text-muted-foreground">
                <summary className="cursor-pointer">Thinking</summary>
                <p className="whitespace-pre-wrap mt-1">{thinking}</p>
              </details>
            )}
            {output && (
              <pre className="text-xs whitespace-pre-wrap max-h-72 overflow-auto font-mono">{output}</pre>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
