'use client';

/**
 * Shared types, stage metadata, API helpers, and the live-run-stream hook for the migration
 * feature (spec v3). The stage console + list page compose these. Streaming reuses the platform's
 * `subscribeRunStream` verbatim (the migration engines publish the same `*_delta` / row frames).
 */
import { useEffect, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { subscribeRunStream, type RunFrame } from '@/lib/run-stream';
import { cn } from '@/lib/utils';
import { Response } from '@/components/ai/response';
import {
  Link2, Search, ClipboardList, Server, Database, Wand2, Rocket,
  Check, Loader2, Circle, Lock,
} from 'lucide-react';

export type MigrationStage =
  | 'connect' | 'detect' | 'plan' | 'provision' | 'transfer' | 'codemod' | 'deploy';

export interface StageInfo {
  status?: string;
  run_id?: string;
  artifacts?: unknown;
  error?: string;
  access?: unknown;
  reason?: string;   // Detect read-failure reason: not_github | private_or_missing | no_access | auth | error
  message?: string;
  note?: string;     // human note (e.g. Transfer no-op / done summary)
  rolled_back?: boolean;  // Deploy: a human recorded a rollback (production alias unchanged)
}

// Step-by-step for connecting GitHub, written for non-technical users.
export const CONNECT_GITHUB_STEPS = [
  'Click "Connect GitHub" below — a GitHub window opens.',
  'Sign in to GitHub if it asks.',
  'Choose the account or organization that owns your app (e.g. your-org).',
  'Under "Repository access", pick "Only select repositories" → your app\'s repo (or "All repositories").',
  'Click "Install & Authorize" — you\'ll come back here.',
  'Come back and click "Retry".',
];

// Tiered help for each Detect read-failure reason. `connect` shows the GitHub steps + button;
// `retry` shows a Retry (re-run Detect) button; `startOver` links back to start a new migration.
export const REASON_HELP: Record<string, {
  title: string; body: string; connect?: boolean; retry?: boolean; startOver?: boolean;
}> = {
  not_github: {
    title: "That's not a GitHub repository",
    body: "The migrator reads your app's code from GitHub — not the Lovable website. Start a new migration with the GitHub repo your Lovable project is connected to (e.g. your-org/your-app). In Lovable → open the project → Settings → GitHub to find or connect it.",
    startOver: true,
  },
  private_or_missing: {
    title: "We couldn't find that repo",
    body: "GitHub returned “not found”. Either the owner/name has a typo, or the repo is private and we don't have access yet. To read a private repo, connect GitHub (read-only, only the repo you pick):",
    connect: true, retry: true,
  },
  no_access: {
    title: "GitHub is connected, but we can't see this repo",
    body: "We have a GitHub connection, but this repo isn't included in it. Re-run the GitHub install and grant access to this repository — or double-check the owner/name.",
    connect: true, retry: true,
  },
  auth: {
    title: "GitHub authorization expired",
    body: "Your GitHub connection needs refreshing. Reconnect GitHub, then retry.",
    connect: true, retry: true,
  },
  empty_tree: {
    title: "Couldn't read the repo's files",
    body: "We reached the repo but got no files — it may be empty, or the connected GitHub token can't read its contents. Reconnect GitHub (grant this repo), or check the repo, then retry.",
    connect: true, retry: true,
  },
  error: {
    title: "Couldn't read the repo",
    body: "Something went wrong reaching GitHub. Please retry in a moment.",
    retry: true,
  },
};

export interface Detected {
  archetype?: string;
  era?: string;
  backend?: string;
  situation?: string;
  key_scheme?: string;
  client_hardcoded?: boolean;
  needs_credentials?: boolean;
  services?: { edge_functions?: boolean; migrations?: boolean; storage?: boolean };
  edge_secrets?: string[];   // third-party secret names the edge functions read (values needed)
  api_base_urls?: string[];  // custom-API backend: hardcoded base URL(s) to repoint (out of scope)
  notes?: string;
  source_ref?: string;
}

export interface Target {
  vercel_project_id?: string;
  vercel_project_name?: string;
  supabase_ref?: string;
  supabase_url?: string;
  supabase_pending?: boolean;
  vercel_url?: string;              // latest deployment URL (preview or production)
  vercel_production_url?: string;   // set once gone live
}

export interface Migration {
  id: string;
  source_repo: string;
  source_ref?: string | null;
  status: string;
  current_stage: MigrationStage;
  phase: string;
  detected?: Detected | null;
  target?: Target | null;
  has_target_secrets?: boolean;
  function_secrets_set?: string[];   // edge-function secret names already stored (values hidden)
  stages: Record<string, StageInfo>;
  created_at?: string;
  updated_at?: string;
}

export const STAGE_META: {
  key: MigrationStage; label: string; icon: React.ComponentType<{ className?: string }>;
  blurb: string; humanGate?: boolean;
}[] = [
  { key: 'connect', label: 'Connect', icon: Link2, blurb: 'Point at the Lovable repo' },
  { key: 'detect', label: 'Detect', icon: Search, blurb: 'Classify + credential gate' },
  { key: 'plan', label: 'Plan', icon: ClipboardList, blurb: 'Reviewable migration plan', humanGate: true },
  { key: 'provision', label: 'Provision', icon: Server, blurb: 'Own Supabase + Vercel' },
  { key: 'transfer', label: 'Transfer', icon: Database, blurb: 'Migrations / data', humanGate: true },
  { key: 'codemod', label: 'Codemod', icon: Wand2, blurb: 'Repoint + rebuild' },
  { key: 'deploy', label: 'Deploy', icon: Rocket, blurb: 'Vercel + verify', humanGate: true },
];

export const STATUS_META: Record<string, { label: string; cls: string }> = {
  created: { label: 'Created', cls: 'bg-muted text-muted-foreground' },
  running: { label: 'Running', cls: 'bg-blue-50 text-blue-700 dark:bg-blue-950 dark:text-blue-300' },
  blocked: { label: 'Blocked', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300' },
  paused: { label: 'Paused', cls: 'bg-amber-50 text-amber-700 dark:bg-amber-950 dark:text-amber-300' },
  live: { label: 'Live', cls: 'bg-green-50 text-green-700 dark:bg-green-950 dark:text-green-300' },
  rolled_back: { label: 'Rolled back', cls: 'bg-muted text-muted-foreground' },
  failed: { label: 'Failed', cls: 'bg-red-50 text-red-700 dark:bg-red-950 dark:text-red-300' },
};

export function StatusPill({ status }: { status: string }) {
  const m = STATUS_META[status] ?? { label: status, cls: 'bg-muted text-muted-foreground' };
  return (
    <span className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', m.cls)}>
      {m.label}
    </span>
  );
}

export const migrationApi = {
  list: (owner: string, repo: string) =>
    apiFetch<{ migrations: Migration[] }>(
      `/migration/migrations?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`),
  get: (id: string) => apiFetch<Migration>(`/migration/migrations/${id}`),
  create: (owner: string, repo: string, source_repo: string, source_ref?: string) =>
    apiFetch<{ migration: Migration; migration_url: string; run_id: string; stream_url: string }>(
      '/migration/migrations',
      { method: 'POST', body: JSON.stringify({ owner, repo, source_repo, source_ref: source_ref || null }) }),
  confirmAccess: (id: string, owner: string, repo: string) =>
    apiFetch<Migration>(`/migration/migrations/${id}/confirm-access`,
      { method: 'POST', body: JSON.stringify({ owner, repo, method: 'oauth' }) }),
  redetect: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/redetect?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  setTargetCredentials: (
    id: string, owner: string, repo: string,
    creds: { vercel_token: string; supabase_mgmt_token?: string; supabase_org?: string; supabase_region?: string },
  ) =>
    apiFetch<Migration>(`/migration/migrations/${id}/target-credentials`,
      { method: 'POST', body: JSON.stringify({ owner, repo, ...creds }) }),
  provision: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/provision?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  transfer: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/transfer?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  codemod: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/codemod?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  deploy: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/deploy?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  goLive: (id: string, owner: string, repo: string) =>
    apiFetch<{ run_id: string }>(
      `/migration/migrations/${id}/go-live?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  rollback: (id: string, owner: string, repo: string) =>
    apiFetch<Migration>(
      `/migration/migrations/${id}/rollback?owner=${encodeURIComponent(owner)}&repo=${encodeURIComponent(repo)}`,
      { method: 'POST' }),
  setFunctionSecrets: (id: string, owner: string, repo: string, secrets: Record<string, string>) =>
    apiFetch<Migration>(`/migration/migrations/${id}/function-secrets`,
      { method: 'POST', body: JSON.stringify({ owner, repo, secrets }) }),
};

const LIVE_CONTROL = new Set(['connected', 'run_completed', 'reconciled']);

/** Subscribe to a run's SSE stream while `runId` is set; accumulate token deltas + row previews,
 *  reconnect on transient drops, and fire `onComplete` on the terminal control frame. */
export function useRunStream(runId: string | null | undefined, onComplete?: () => void) {
  const [text, setText] = useState('');
  const [rows, setRows] = useState<{ id: string; preview?: string; is_error?: boolean }[]>([]);
  const [streaming, setStreaming] = useState(false);
  const bufRef = useRef('');
  const rafRef = useRef<number | null>(null);
  const onCompleteRef = useRef(onComplete);
  onCompleteRef.current = onComplete;

  useEffect(() => {
    if (!runId) { setText(''); setRows([]); setStreaming(false); return; }
    const ac = new AbortController();
    bufRef.current = '';
    setText('');
    setRows([]);
    const flush = () => {
      if (rafRef.current != null) return;
      rafRef.current = requestAnimationFrame(() => { rafRef.current = null; setText(bufRef.current); });
    };
    const onFrame = (f: RunFrame) => {
      const t = f.type;
      if (t && LIVE_CONTROL.has(t)) {
        if (t === 'connected') { setStreaming(true); return; }
        setStreaming(false);
        ac.abort();
        onCompleteRef.current?.();
        return;
      }
      if (t === 'text_delta' || t === 'thinking_delta') {
        bufRef.current += f.text ?? '';
        flush();
        return;
      }
      if (f.id) {
        const id = f.id;
        setRows((prev) => (prev.some((r) => r.id === id)
          ? prev
          : [...prev, { id, preview: f.preview as string | undefined, is_error: !!f.is_error }]));
      }
    };
    setStreaming(true);
    (async () => {
      while (!ac.signal.aborted) {
        try {
          await subscribeRunStream(runId, { signal: ac.signal, onFrame });
        } catch (e) {
          if ((e as { name?: string })?.name === 'AbortError' || ac.signal.aborted) break;
        }
        if (ac.signal.aborted) break;
        setStreaming(false);
        await new Promise((r) => setTimeout(r, 1500));
      }
    })();
    return () => {
      ac.abort();
      if (rafRef.current != null) { cancelAnimationFrame(rafRef.current); rafRef.current = null; }
      setStreaming(false);
    };
  }, [runId]);

  return { text, rows, streaming };
}

export function LiveDot() {
  return (
    <span className="relative flex h-2 w-2">
      <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-red-500 opacity-75" />
      <span className="relative inline-flex h-2 w-2 rounded-full bg-red-500" />
    </span>
  );
}

export function MigrationStepper({ migration }: { migration: Migration }) {
  const stagesState = migration.stages || {};
  const currentIdx = STAGE_META.findIndex((s) => s.key === migration.current_stage);
  return (
    <nav className="space-y-0.5">
      {STAGE_META.map((s, i) => {
        const st = stagesState[s.key]?.status;
        const done = st === 'done';
        const blocked = migration.status === 'blocked' && s.key === migration.current_stage;
        const active = i === currentIdx && !done && !blocked;
        const Icon = done ? Check : blocked ? Lock : active ? Loader2 : Circle;
        return (
          <div key={s.key} className={cn('flex items-start gap-2 rounded-md px-2 py-1.5', (active || blocked) && 'bg-muted')}>
            <Icon
              className={cn(
                'mt-0.5 h-4 w-4 shrink-0',
                done && 'text-green-600',
                blocked && 'text-amber-600',
                active && 'animate-spin text-primary',
                !done && !active && !blocked && 'text-muted-foreground/50',
              )}
            />
            <div className="min-w-0">
              <div className={cn('text-sm font-medium', !done && !active && !blocked && 'text-muted-foreground')}>
                {s.label}
                {s.humanGate && (
                  <span className="ml-1.5 rounded bg-muted px-1 text-[9px] font-semibold uppercase tracking-wide text-muted-foreground">
                    gate
                  </span>
                )}
              </div>
              <div className="truncate text-xs text-muted-foreground">{s.blurb}</div>
            </div>
          </div>
        );
      })}
    </nav>
  );
}

export function RunStreamPane({
  text, rows, streaming,
}: { text: string; rows: { id: string; preview?: string; is_error?: boolean }[]; streaming: boolean }) {
  const empty = !text && rows.length === 0;
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center gap-2 border-b px-3 py-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">
        Run stream {streaming && <LiveDot />}
      </div>
      <div className="flex-1 overflow-auto p-3">
        {empty && (
          <p className="text-xs text-muted-foreground">
            {streaming ? 'Waiting for the run to emit…' : 'No active run.'}
          </p>
        )}
        {text && <Response>{text}</Response>}
        {rows.length > 0 && (
          <div className="mt-3 space-y-1">
            {rows.map((r) => (
              <div key={r.id} className={cn('rounded border px-2 py-1 text-xs', r.is_error && 'border-red-300 text-red-600')}>
                {r.preview}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
