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
import { Sparkles, Upload, Loader2, FileText, Activity, Plus, Github } from 'lucide-react';
import { subscribeRunStream } from '@/lib/run-stream';
import { Reasoning } from '@/components/ai/reasoning';
import { Response } from '@/components/ai/response';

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

export function SpecStudioChat({
  repos: initialRepos,
  onSpecCreated,
  activeRepo,
  onAttachRepo,
  onSpecSelected,
  layout = 'card',
  children,
}: {
  repos: Repo[];
  // Fired when a generate/upload run finishes and a spec doc exists — lets a host (the Builder)
  // surface the doc's captured clarifying questions as separate answerable cards.
  onSpecCreated?: (info: { owner: string; repo: string; docId: string }) => void;
  // Builder host context: when set, the project is chosen upstream (left rail), so we drop the
  // redundant project picker and show a SPEC picker instead; the GitHub attach CTA lives here too.
  activeRepo?: string;
  onAttachRepo?: (text: string) => void;
  onSpecSelected?: (docId: string) => void;
  // 'card'  → the dashboard widget (bordered Card, everything stacked).
  // 'panel' → the Builder middle pane: a full-height chat column whose transcript (empty-state,
  //           streamed run, and `children` such as the clarifying-questions panel) scrolls above
  //           a sticky composer pinned to the bottom.
  layout?: 'card' | 'panel';
  children?: React.ReactNode;
}) {
  const [repos, setRepos] = useState<Repo[]>(initialRepos);
  useEffect(() => { setRepos(initialRepos); }, [initialRepos]);

  // Only repos we can resolve an owner for can host a spec.
  const usable = repos.filter((r) => r.owner?.username);
  const [target, setTarget] = useState<string>(''); // "owner/name"
  useEffect(() => {
    if (!activeRepo && !target && usable.length) setTarget(`${usable[0].owner!.username}/${usable[0].name}`);
  }, [usable, target, activeRepo]);
  // Builder controls the project via the left rail → keep target in sync.
  useEffect(() => { if (activeRepo) setTarget(activeRepo); }, [activeRepo]);

  // Specs of the active project — the composer's picker in Builder context.
  const [specs, setSpecs] = useState<{ id: string; title: string }[]>([]);
  const [pickedSpec, setPickedSpec] = useState('');
  useEffect(() => {
    if (!activeRepo) { setSpecs([]); return; }
    const [o, ...rest] = activeRepo.split('/');
    const r = rest.join('/');
    let cancelled = false;
    apiFetch<{ id: string; title: string }[]>(`/repos/${o}/${r}/documents/specs-overview`)
      .then((res) => { if (!cancelled) setSpecs(Array.isArray(res) ? res : []); })
      .catch(() => { if (!cancelled) setSpecs([]); });
    setPickedSpec('');
    return () => { cancelled = true; };
  }, [activeRepo]);

  const [prompt, setPrompt] = useState('');
  // "Kind of spec" = the target project's document category. Drives which structure template the
  // backend spec_writer drafts against (product-spec by default). Fetched per project.
  const [category, setCategory] = useState('product-spec');
  const [categories, setCategories] = useState<{ slug: string; name: string }[]>([]);
  useEffect(() => {
    const [o, r] = target.split('/');
    if (!o || !r) { setCategories([]); return; }
    let cancelled = false;
    apiFetch<{ slug: string; name: string }[]>(`/repos/${o}/${r}/document-categories`)
      .then((rows) => {
        if (cancelled) return;
        const list = Array.isArray(rows) ? rows : [];
        setCategories(list);
        // Keep a valid selection: prefer product-spec, else the first category.
        setCategory((cur) =>
          list.some((c) => c.slug === cur)
            ? cur
            : (list.find((c) => c.slug === 'product-spec')?.slug ?? list[0]?.slug ?? 'product-spec'),
        );
      })
      .catch(() => { if (!cancelled) setCategories([]); });
    return () => { cancelled = true; };
  }, [target]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Inline "create new project" — name + optional stack (drives code-gen scaffolding).
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [newType, setNewType] = useState('');   // '' = no stack; else a PROJECT_TYPES value

  // Live run state.
  const [launch, setLaunch] = useState<Launch | null>(null);
  const [thinking, setThinking] = useState('');
  const [output, setOutput] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [done, setDone] = useState(false);
  // Transport + rAF-batched buffers: token deltas accumulate in a ref and flush to state once per
  // frame so a fast stream doesn't trigger a re-render storm.
  const abortRef = useRef<AbortController | null>(null);
  const bufRef = useRef({ thinking: '', output: '' });
  const rafRef = useRef<number | null>(null);

  useEffect(() => () => {
    abortRef.current?.abort();
    if (rafRef.current != null) cancelAnimationFrame(rafRef.current);
  }, []);

  const splitTarget = () => {
    const [owner, ...rest] = target.split('/');
    return { owner, repo: rest.join('/') };
  };

  async function createProject() {
    const name = newName.trim();
    if (!name) return;
    setError(null);
    try {
      await apiFetch('/repos', {
        method: 'POST',
        body: JSON.stringify({ name, visibility: 'private', project_type: newType || undefined }),
      });
      const res = await apiFetch<{ repositories: Repo[] }>('/repos');
      const next = res.repositories || [];
      setRepos(next);
      const made = next.find((r) => r.name === name && r.owner?.username);
      if (made) setTarget(`${made.owner!.username}/${made.name}`);
      setCreating(false);
      setNewName('');
      setNewType('');
    } catch (e: any) {
      setError(e?.message || 'Could not create the project');
    }
  }

  function scheduleFlush() {
    if (rafRef.current != null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setThinking(bufRef.current.thinking);
      setOutput(bufRef.current.output);
    });
  }

  // Pull the run's persisted timeline (thinking + drafted answer) and fill anything the live
  // stream hasn't. This is what makes the window show the result regardless of the live path:
  // it works whenever the run actually executed, independent of RUN_STREAM_FANOUT / eager timing.
  async function consolidate(runId: string): Promise<string> {
    let status = '';
    try {
      const run = await apiFetch<{ status: string }>(`/runs/${runId}`);
      status = (run.status || '').toLowerCase();
    } catch { /* keep polling */ }
    try {
      const res = await apiFetch<{ events: Array<{ type: string; role?: string | null; preview?: string | null }> }>(
        `/runs/${runId}/events`,
      );
      const rows = res.events || [];
      if (!bufRef.current.thinking) {
        const think = rows.filter((e) => e.type === 'thinking').map((e) => e.preview || '').join('\n').trim();
        if (think) { bufRef.current.thinking = think; setThinking(think); }
      }
      if (!bufRef.current.output) {
        const msg = [...rows].reverse().find((e) => e.type === 'message' && e.role === 'assistant' && e.preview);
        if (msg?.preview) { bufRef.current.output = msg.preview; setOutput(msg.preview); }
      }
    } catch { /* ignore — poll will retry */ }
    return status;
  }

  async function startStream(l: Launch) {
    abortRef.current?.abort();
    const ac = new AbortController();
    abortRef.current = ac;
    bufRef.current = { thinking: '', output: '' };
    setThinking(''); setOutput(''); setDone(false); setError(null); setStreaming(true);

    // (1) Live token stream — best-effort (needs a worker + RUN_STREAM_FANOUT=redis to deliver
    // frames cross-process). Degrades silently to the poll below when it can't.
    const live = subscribeRunStream(l.run_id, {
      signal: ac.signal,
      onFrame: (f) => {
        if (f.type === 'thinking_delta') { bufRef.current.thinking += f.text ?? ''; scheduleFlush(); return; }
        if (f.type === 'text_delta') { bufRef.current.output += f.text ?? ''; scheduleFlush(); return; }
        if (f.type === 'run_completed' || f.type === 'reconciled') { ac.abort(); return; }
        if (f.type === 'message' && f.role === 'assistant' && f.preview && !bufRef.current.output) {
          bufRef.current.output = f.preview; scheduleFlush();
        }
      },
    }).catch((e: any) => { if (e?.name !== 'AbortError') { /* the poll surfaces the result */ } });

    // (2) Durable consolidation poll — finalizes from the persisted timeline whether or not the
    // live stream delivered, so the window shows the result as long as the run executed.
    const poll = (async () => {
      const t0 = Date.now();
      const DEADLINE_MS = 180_000;
      for (;;) {
        await new Promise((r) => setTimeout(r, 2000));
        if (ac.signal.aborted) return;
        const status = await consolidate(l.run_id);
        if (status === 'completed' || status === 'failed' || status === 'aborted') { ac.abort(); return; }
        if (Date.now() - t0 > DEADLINE_MS) { ac.abort(); return; }
      }
    })();

    try {
      await Promise.race([live, poll]);
      await consolidate(l.run_id); // final pass (covers the live run_completed path)
    } finally {
      ac.abort(); // stop the dangling poll
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setThinking(bufRef.current.thinking);
      setOutput(bufRef.current.output);
      setStreaming(false);
      setDone(true);
      // Draft produced → the doc exists and its open questions are captured; let the host surface
      // them as answerable cards.
      if (bufRef.current.output && l.document_id) {
        onSpecCreated?.({ owner: l.owner, repo: l.repo, docId: l.document_id });
      }
      if (!bufRef.current.output && !bufRef.current.thinking) {
        setError(
          'No output yet — the run may still be pending. Make sure the background worker is running ' +
          '(and set RUN_STREAM_FANOUT=redis for live token streaming).',
        );
      }
    }
  }

  async function run(mode: 'generate' | 'upload' | 'refine' | 'build', file?: File) {
    if (busy) return;
    const { owner, repo } = splitTarget();
    if (!owner || !repo) { setError('Pick or create a project first'); return; }
    if (mode === 'generate' && !prompt.trim()) { setError('Describe the spec you want'); return; }
    if (mode === 'refine') {
      if (!pickedSpec) { setError('Select a spec to refine'); return; }
      if (!prompt.trim()) { setError('Describe the change to make'); return; }
    }
    if (mode === 'build' && !pickedSpec) { setError('Select a spec to build'); return; }
    setBusy(true); setError(null); setLaunch(null);
    try {
      let res: LaunchResponse;
      if (mode === 'generate') {
        res = await apiFetch<LaunchResponse>('/studio/specs/generate', {
          method: 'POST', body: JSON.stringify({ owner, repo, prompt, category }),
        });
      } else if (mode === 'refine') {
        // Freeform refine: fold the typed change into the selected spec (preserves stable IDs).
        const rr = await apiFetch<{ run_id: string; stream_url: string }>(
          `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documents/${pickedSpec}/refine`,
          { method: 'POST', body: JSON.stringify({ instruction: prompt }) });
        res = { run_id: rr.run_id, status: 'running', stream_url: rr.stream_url,
                document_id: pickedSpec, spec_url: `/${owner}/${repo}/docs/${pickedSpec}` };
      } else if (mode === 'build') {
        // Build the selected spec — the execution router picks preview vs autonomous.
        const br = await apiFetch<{ run_id: string; stream_url: string; route?: string }>(
          '/studio/build',
          { method: 'POST', body: JSON.stringify({ owner, repo, document_id: pickedSpec, mode: 'interactive' }) });
        res = { run_id: br.run_id, status: 'running', stream_url: br.stream_url,
                document_id: pickedSpec, spec_url: `/${owner}/${repo}/docs/${pickedSpec}` };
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

  // Stage-aware: with a spec selected, the primary action is to build it (+ refine); otherwise draft.
  const specSelected = Boolean(activeRepo && pickedSpec);

  // ── Reusable pieces (shared by the card + panel layouts) ───────────────────
  // Target: Builder shows a Spec picker (project is chosen in the left rail); the dashboard
  // shows the Project picker.
  const pickerRow = activeRepo ? (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-sm text-muted-foreground">Spec</span>
      <select
        value={pickedSpec}
        onChange={(e) => { const id = e.target.value; setPickedSpec(id); if (id) onSpecSelected?.(id); }}
        className="h-8 max-w-[280px] rounded-md border bg-background px-2 text-sm"
      >
        <option value="">New spec…</option>
        {specs.map((s) => <option key={s.id} value={s.id}>{s.title || 'Untitled'}</option>)}
      </select>
    </div>
  ) : (
    <div className="flex items-center gap-2 flex-wrap">
      <span className="text-sm text-muted-foreground">Project</span>
      {creating ? (
        <>
          <Input
            autoFocus value={newName} onChange={(e) => setNewName(e.target.value)}
            placeholder="new-project-name" className="h-8 w-56"
            onKeyDown={(e) => { if (e.key === 'Enter') createProject(); }}
          />
          <select
            value={newType}
            onChange={(e) => setNewType(e.target.value)}
            className="h-8 rounded-md border bg-background px-2 text-sm"
            title="Stack — seeds a prebuilt template for code generation"
          >
            <option value="">No stack</option>
            <option value="python">Python</option>
            <option value="nextjs">Next.js</option>
            <option value="java-spring-boot">Java / Spring Boot</option>
          </select>
          <Button size="sm" onClick={createProject}>Create</Button>
          <Button size="sm" variant="ghost" onClick={() => { setCreating(false); setNewName(''); setNewType(''); }}>Cancel</Button>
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
  );

  const composer = (
    <>
      <Textarea
        value={prompt}
        onChange={(e) => setPrompt(e.target.value)}
        placeholder={specSelected
          ? 'Describe a change to this spec (e.g. add rate-limiting to FR-2), then Refine…'
          : 'e.g. A Slack integration that posts an alert to a channel when a run fails…'}
        rows={3}
        disabled={busy}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) run(specSelected ? 'refine' : 'generate'); }}
      />

      <div className="flex items-center gap-2">
        {onAttachRepo && (
          <Button
            variant="outline" size="icon" title="Attach an existing GitHub repo"
            onClick={() => {
              const p = prompt.trim();
              // If the prompt is a repo ref (owner/repo or a github URL) attach it; otherwise
              // just open the attach picker in the pane.
              const isRepo = /github\.com\//.test(p) || /^[\w.-]+\/[\w.-]+$/.test(p);
              onAttachRepo(isRepo ? p : '');
            }}
            disabled={busy}
          >
            <Github className="h-4 w-4" />
          </Button>
        )}
        {specSelected ? (
          <>
            <Button onClick={() => run('build')} disabled={busy}>
              {busy ? <Loader2 className="h-4 w-4 mr-1 animate-spin" /> : <Sparkles className="h-4 w-4 mr-1" />}
              Generate code
            </Button>
            <Button variant="outline" onClick={() => run('refine')} disabled={busy || !prompt.trim()}>
              Refine spec
            </Button>
          </>
        ) : (
          <>
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              disabled={busy || !target}
              title="Kind of spec — picks the structure template the draft follows"
              className="h-9 max-w-[180px] rounded-md border bg-background px-2 text-sm"
            >
              {categories.length === 0 && <option value="product-spec">Product Spec</option>}
              {categories.map((c) => <option key={c.slug} value={c.slug}>{c.name}</option>)}
            </select>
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
          </>
        )}
        <span className="text-xs text-muted-foreground ml-auto">
          {specSelected ? 'Type a change → Refine · or Generate code to build' : '⌘/Ctrl+Enter to generate'}
        </span>
      </div>
    </>
  );

  const errorNode = error ? <p className="text-sm text-destructive">{error}</p> : null;

  const liveRunNode = launch ? (
    <div className="rounded-xl border bg-muted/30 p-3 space-y-2">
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
      <Reasoning text={thinking} active={streaming && !output} />
      {output && (
        <div className="max-h-80 overflow-auto rounded-lg border bg-background p-3">
          <Response>{output}</Response>
        </div>
      )}
    </div>
  ) : null;

  // ── Panel layout: full-height chat column with a sticky composer (Builder) ──
  if (layout === 'panel') {
    const showIntro = !launch && !children;
    return (
      <div className="flex h-full flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {showIntro && (
            <div className="flex h-full flex-col items-center justify-center px-6 text-center">
              <div className="mb-3 flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-[hsl(var(--copper))] to-[hsl(var(--terracotta))] text-white shadow-lg shadow-[hsl(var(--copper))]/20">
                <Sparkles className="h-7 w-7" />
              </div>
              <h2 className="text-base font-semibold">Start with a spec</h2>
              <p className="mt-1 max-w-sm text-sm text-muted-foreground">
                Describe an idea to draft a spec, upload one, or resume an existing spec —
                then watch the orchestrator take it from there.
              </p>
            </div>
          )}
          {liveRunNode}
          {children}
        </div>
        <div className="shrink-0 space-y-2 border-t bg-background/80 p-3 backdrop-blur supports-[backdrop-filter]:bg-background/60">
          {pickerRow}
          {composer}
          {errorNode}
        </div>
      </div>
    );
  }

  // ── Card layout: the dashboard widget (unchanged) ──────────────────────────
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
        {pickerRow}
        {composer}
        {errorNode}
        {liveRunNode}
      </CardContent>
    </Card>
  );
}
