'use client';

/** Migration stage console (spec v3): left = stage stepper, center = active-stage panel + CTA,
 *  right = live run stream. This slice fully wires Connect + Detect end-to-end; later stages
 *  render as placeholders behind their human gates. */
import { useState } from 'react';
import Link from 'next/link';
import { useParams } from 'next/navigation';
import { useQuery, useMutation } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { queryKeys } from '@/lib/query-keys';
import { ArrowLeft, Loader2, ShieldCheck, RefreshCw, AlertTriangle, CheckCircle2, Github, Server, Database, Wand2, Rocket, ExternalLink, Undo2 } from 'lucide-react';
import {
  migrationApi, MigrationStepper, RunStreamPane, StatusPill, useRunStream,
  REASON_HELP, CONNECT_GITHUB_STEPS,
  type Migration, type Detected,
} from '../_shared';

function Field({ label, value }: { label: string; value?: React.ReactNode }) {
  if (value == null || value === '') return null;
  return (
    <div className="space-y-0.5">
      <div className="text-[11px] uppercase tracking-wide text-muted-foreground">{label}</div>
      <div className="text-sm font-medium">{value}</div>
    </div>
  );
}

function DetectedGrid({ d }: { d: Detected }) {
  const services = d.services || {};
  const usedServices = Object.entries(services).filter(([, v]) => v).map(([k]) => k);
  return (
    <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
      <Field label="Archetype" value={d.archetype} />
      <Field label="Era" value={d.era} />
      <Field label="Backend" value={d.backend} />
      <Field label="Situation" value={d.situation} />
      <Field label="Key scheme" value={d.key_scheme} />
      <Field label="Client" value={d.client_hardcoded === undefined ? undefined : (d.client_hardcoded ? 'hardcoded' : 'env-driven')} />
      {usedServices.length > 0 && <Field label="Services" value={usedServices.join(', ')} />}
      {d.notes && <div className="col-span-full"><Field label="Notes" value={d.notes} /></div>}
    </div>
  );
}

export default function MigrationConsolePage() {
  const { owner, repo, id } = useParams<{ owner: string; repo: string; id: string }>();

  const migQuery = useQuery({
    queryKey: queryKeys.migrations.detail(owner, repo, id),
    queryFn: () => migrationApi.get(id),
    refetchInterval: (q) => {
      const m = q.state.data as Migration | undefined;
      const cur = m?.stages?.[m.current_stage];
      return cur?.status === 'running' ? 2500 : false;
    },
  });

  const m = migQuery.data;
  const cur = m ? m.stages?.[m.current_stage] : undefined;
  const activeRunId = cur?.status === 'running' ? (cur.run_id ?? null) : null;
  const { text, rows, streaming } = useRunStream(activeRunId, () => migQuery.refetch());

  const confirm = useMutation({
    mutationFn: () => migrationApi.confirmAccess(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const redetect = useMutation({
    mutationFn: () => migrationApi.redetect(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const [vercelToken, setVercelToken] = useState('');
  const [supabaseMgmtToken, setSupabaseMgmtToken] = useState('');
  const [supabaseOrg, setSupabaseOrg] = useState('');
  const setCreds = useMutation({
    mutationFn: () => migrationApi.setTargetCredentials(id, owner, repo, {
      vercel_token: vercelToken,
      supabase_mgmt_token: supabaseMgmtToken || undefined,
      supabase_org: supabaseOrg || undefined,
    }),
    onSuccess: () => { setVercelToken(''); setSupabaseMgmtToken(''); setSupabaseOrg(''); migQuery.refetch(); },
  });
  const provisionMut = useMutation({
    mutationFn: () => migrationApi.provision(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const transferMut = useMutation({
    mutationFn: () => migrationApi.transfer(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const codemodMut = useMutation({
    mutationFn: () => migrationApi.codemod(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const deployMut = useMutation({
    mutationFn: () => migrationApi.deploy(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const goLiveMut = useMutation({
    mutationFn: () => migrationApi.goLive(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const rollbackMut = useMutation({
    mutationFn: () => migrationApi.rollback(id, owner, repo),
    onSuccess: () => migQuery.refetch(),
  });
  const [fnSecrets, setFnSecrets] = useState<Record<string, string>>({});
  const fnSecretsMut = useMutation({
    mutationFn: () => migrationApi.setFunctionSecrets(id, owner, repo, fnSecrets),
    onSuccess: () => { setFnSecrets({}); migQuery.refetch(); },
  });

  if (migQuery.isLoading) {
    return <div className="p-6 text-sm text-muted-foreground">Loading migration…</div>;
  }
  if (migQuery.isError || !m) {
    return (
      <div className="p-6 text-sm">
        <Link href={`/${owner}/${repo}/migrate`} className="text-muted-foreground hover:text-foreground">
          ← Migrations
        </Link>
        <p className="mt-2 text-red-600">
          Couldn&apos;t load this migration{migQuery.error ? `: ${(migQuery.error as Error).message}` : ''}.
        </p>
      </div>
    );
  }

  const det = m.detected;
  const detectInfo = m.stages?.detect;
  const detecting = detectInfo?.status === 'running';
  const readFailed = detectInfo?.status === 'blocked' && !!detectInfo?.reason;
  const help = readFailed ? (REASON_HELP[detectInfo!.reason as string] ?? REASON_HELP.error) : null;
  const needsCreds = !!det?.needs_credentials;
  const provisionInfo = m.stages?.provision;
  const provisioning = provisionInfo?.status === 'running';
  const transferInfo = m.stages?.transfer;
  const codemodInfo = m.stages?.codemod;
  const deployInfo = m.stages?.deploy;
  // Surface any action (launch) failure — the stage panels show runtime failures, this shows
  // failed POSTs (bad request / network / 500) that otherwise silently re-enable the button.
  const actionError = (confirm.error || redetect.error || setCreds.error
    || provisionMut.error || transferMut.error || codemodMut.error || fnSecretsMut.error
    || deployMut.error || goLiveMut.error || rollbackMut.error) as Error | undefined;

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-col">
      <div className="flex items-center gap-3 border-b px-4 py-3">
        <Link href={`/${owner}/${repo}/migrate`} className="text-muted-foreground hover:text-foreground">
          <ArrowLeft className="h-4 w-4" />
        </Link>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold">{m.source_repo}</div>
          <div className="text-xs text-muted-foreground">Lovable → Vercel + own Supabase</div>
        </div>
        <StatusPill status={m.status} />
      </div>

      <div className="flex min-h-0 flex-1">
        {/* Left: stage stepper */}
        <aside className="w-60 shrink-0 overflow-auto border-r p-3">
          <MigrationStepper migration={m} />
        </aside>

        {/* Center: active-stage panel */}
        <main className="min-w-0 flex-1 overflow-auto p-6">
          {actionError && (
            <div className="mb-4 flex items-start gap-2 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{actionError.message}</span>
            </div>
          )}
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-lg font-semibold">Detect</h2>
            <Button
              variant="ghost" size="sm"
              onClick={() => redetect.mutate()}
              disabled={redetect.isPending || detecting}
            >
              <RefreshCw className={`mr-1.5 h-3.5 w-3.5 ${redetect.isPending ? 'animate-spin' : ''}`} />
              Re-run Detect
            </Button>
          </div>

          {detecting && !det && (
            <div className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" /> Classifying {m.source_repo}… watch the run stream →
            </div>
          )}

          {readFailed && help && (
            <div className="space-y-3 rounded-md border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950">
              <div className="flex items-center gap-2 text-sm font-medium text-amber-800 dark:text-amber-200">
                <AlertTriangle className="h-4 w-4" /> {help.title}
              </div>
              <p className="text-sm text-amber-800/90 dark:text-amber-200/90">{help.body}</p>
              {help.connect && (
                <ol className="ml-4 list-decimal space-y-1 text-sm text-amber-800/90 dark:text-amber-200/90">
                  {CONNECT_GITHUB_STEPS.map((s, i) => <li key={i}>{s}</li>)}
                </ol>
              )}
              <div className="flex flex-wrap items-center gap-2 pt-1">
                {help.connect && (
                  <Button asChild>
                    <Link href="/settings"><Github className="mr-2 h-4 w-4" />Connect GitHub</Link>
                  </Button>
                )}
                {help.retry && (
                  <Button variant="outline" onClick={() => redetect.mutate()} disabled={redetect.isPending}>
                    <RefreshCw className={`mr-2 h-4 w-4 ${redetect.isPending ? 'animate-spin' : ''}`} /> Retry
                  </Button>
                )}
                {help.startOver && (
                  <Button asChild variant="outline">
                    <Link href={`/${owner}/${repo}/migrate`}>Start a new migration</Link>
                  </Button>
                )}
              </div>
            </div>
          )}

          {det && (
            <div className="space-y-5">
              <DetectedGrid d={det} />

              {needsCreds ? (
                <div className="rounded-md border border-amber-300 bg-amber-50 p-4 dark:border-amber-800 dark:bg-amber-950">
                  <div className="flex items-center gap-2 text-sm font-medium text-amber-800 dark:text-amber-200">
                    <ShieldCheck className="h-4 w-4" /> Extraction access required
                  </div>
                  <p className="mt-1 text-sm text-amber-800/90 dark:text-amber-200/90">
                    This looks like a Lovable&nbsp;Cloud project. Connect Supabase (or provide the DB
                    connection string + service-role key) so we can migrate your data and users. Without
                    access we can only rebuild the schema from <code>types.ts</code> — existing data and
                    users would <strong>not</strong> be recovered.
                  </p>
                  <div className="mt-3 flex items-center gap-2">
                    <Button onClick={() => confirm.mutate()} disabled={confirm.isPending}>
                      {confirm.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <ShieldCheck className="mr-2 h-4 w-4" />}
                      Connect Supabase
                    </Button>
                    <span className="text-xs text-amber-700/80 dark:text-amber-300/80">Human approval — releases the gate.</span>
                  </div>
                </div>
              ) : (
                <div className="rounded-md border border-green-300 bg-green-50 p-4 dark:border-green-800 dark:bg-green-950">
                  <div className="flex items-center gap-2 text-sm font-medium text-green-800 dark:text-green-200">
                    <CheckCircle2 className="h-4 w-4" /> Ready to plan
                  </div>
                  <p className="mt-1 text-sm text-green-800/90 dark:text-green-200/90">
                    Detect classified this app and access is available. The next stage (Plan) produces a
                    reviewable migration plan for your approval.
                  </p>
                  <div className="mt-3">
                    <Button disabled title="Plan stage lands next">Review plan (coming soon)</Button>
                  </div>
                </div>
              )}
            </div>
          )}

          {det && !readFailed && (
            <div className="mt-6 space-y-3 rounded-md border p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Server className="h-4 w-4" /> Provision — Vercel + Supabase target
              </div>
              {m.target ? (
                <div className="space-y-1 text-sm">
                  <div className="flex items-center gap-2 font-medium text-green-700 dark:text-green-400">
                    <CheckCircle2 className="h-4 w-4" /> Provisioned
                  </div>
                  <div className="text-muted-foreground">
                    Vercel project: <span className="font-medium text-foreground">{m.target.vercel_project_name}</span>
                  </div>
                  {m.target.supabase_ref && (
                    <div className="text-muted-foreground">
                      Supabase target: <span className="font-medium text-foreground">{m.target.supabase_ref}</span>
                    </div>
                  )}
                  {m.target.supabase_pending && (
                    <div className="text-amber-600 dark:text-amber-400">
                      Supabase target pending — Situation B project-creation lands next.
                    </div>
                  )}
                </div>
              ) : provisioning ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" /> Provisioning… watch the run stream →
                </div>
              ) : (
                <div className="space-y-3">
                  {provisionInfo?.status === 'blocked' && provisionInfo?.message && (
                    <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{provisionInfo.message}
                    </div>
                  )}
                  {!m.has_target_secrets ? (
                    <div className="space-y-2">
                      <p className="text-sm text-muted-foreground">
                        Paste a <strong>Vercel access token</strong> (Vercel → Account Settings → Tokens) so we can
                        create the target project. Stored encrypted, used only for provisioning.
                      </p>
                      <Input
                        type="password" placeholder="Vercel token (vercel_xxx)" value={vercelToken}
                        onChange={(e) => setVercelToken(e.target.value)}
                      />
                      {det?.situation !== 'own' && (
                        <div className="space-y-2 rounded border border-amber-300 bg-amber-50/50 p-2 dark:border-amber-800 dark:bg-amber-950/30">
                          <p className="text-xs text-amber-800 dark:text-amber-200">
                            This is a Lovable&nbsp;Cloud app, so we&apos;ll create a <strong>new</strong> Supabase project for it.
                            Paste a Supabase <strong>Management</strong> token (supabase.com → Account → Access Tokens). Org is optional
                            if your account has a single org.
                          </p>
                          <Input
                            type="password" placeholder="Supabase Management token (sbp_xxx)" value={supabaseMgmtToken}
                            onChange={(e) => setSupabaseMgmtToken(e.target.value)}
                          />
                          <Input
                            placeholder="Supabase org id (optional)" value={supabaseOrg}
                            onChange={(e) => setSupabaseOrg(e.target.value)}
                          />
                        </div>
                      )}
                      <Button variant="outline" onClick={() => setCreds.mutate()} disabled={!vercelToken.trim() || setCreds.isPending}>
                        {setCreds.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                        Save credentials
                      </Button>
                    </div>
                  ) : (
                    <div className="flex items-center gap-2">
                      <Button onClick={() => provisionMut.mutate()} disabled={provisionMut.isPending}>
                        {provisionMut.isPending
                          ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Provisioning…</>
                          : <><Server className="mr-2 h-4 w-4" />Provision</>}
                      </Button>
                      <span className="text-xs text-muted-foreground">Vercel token saved ✓</span>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {det && !readFailed && (det.edge_secrets?.length ?? 0) > 0 && (
            <div className="mt-4 space-y-3 rounded-md border p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <ShieldCheck className="h-4 w-4" /> Edge-function secrets
              </div>
              <p className="text-sm text-muted-foreground">
                Your edge functions read these secrets (Supabase-provided ones are auto-set). Paste the values
                for the rest — stored encrypted, applied to the target during Transfer.
              </p>
              <div className="space-y-2">
                {det.edge_secrets!.map((nm) => {
                  const isSet = (m.function_secrets_set || []).includes(nm);
                  return (
                    <div key={nm} className="flex items-center gap-2">
                      <code className="w-56 shrink-0 truncate text-xs">{nm}</code>
                      <Input
                        type="password"
                        placeholder={isSet ? '•••••• (saved — re-enter to change)' : 'value'}
                        value={fnSecrets[nm] ?? ''}
                        onChange={(e) => setFnSecrets((s) => ({ ...s, [nm]: e.target.value }))}
                        className="flex-1"
                      />
                      {isSet && <CheckCircle2 className="h-4 w-4 shrink-0 text-green-600" />}
                    </div>
                  );
                })}
              </div>
              <Button
                variant="outline"
                onClick={() => fnSecretsMut.mutate()}
                disabled={fnSecretsMut.isPending || Object.values(fnSecrets).every((v) => !v?.trim())}
              >
                {fnSecretsMut.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
                Save secrets
              </Button>
            </div>
          )}

          {det && !readFailed && m.target && (
            <div className="mt-4 space-y-3 rounded-md border p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Database className="h-4 w-4" /> Transfer — schema → target Supabase
              </div>
              {transferInfo?.status === 'done' ? (
                <div className="flex items-center gap-2 text-sm font-medium text-green-700 dark:text-green-400">
                  <CheckCircle2 className="h-4 w-4" /> {transferInfo.note || 'Schema applied'}
                </div>
              ) : transferInfo?.status === 'running' ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" /> Transferring… watch the run stream →
                </div>
              ) : (
                <div className="space-y-2">
                  {transferInfo?.status === 'blocked' && transferInfo?.message && (
                    <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{transferInfo.message}
                    </div>
                  )}
                  <p className="text-sm text-muted-foreground">
                    Clone the repo in a VM and apply the schema (<code>supabase db push</code>) to the target project.
                    {det?.situation === 'own' && ' (Situation A: data already lives in your project — this is a no-op.)'}
                  </p>
                  <Button onClick={() => transferMut.mutate()} disabled={transferMut.isPending}>
                    {transferMut.isPending
                      ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Transferring…</>
                      : <><Database className="mr-2 h-4 w-4" />Transfer schema</>}
                  </Button>
                </div>
              )}
            </div>
          )}

          {det && !readFailed && m.target && det.backend !== 'none' && (
            <div className="mt-4 space-y-3 rounded-md border p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Wand2 className="h-4 w-4" /> Codemod — repoint the app to the target
              </div>
              {codemodInfo?.status === 'done' ? (
                <div className="space-y-2">
                  <div className="flex items-center gap-2 text-sm font-medium text-green-700 dark:text-green-400">
                    <CheckCircle2 className="h-4 w-4" /> {codemodInfo.note || 'Repointed'}
                  </div>
                  {(() => {
                    const list = (codemodInfo.artifacts as { oauth_checklist?: string[] })?.oauth_checklist;
                    return list && list.length > 0 ? (
                      <div className="rounded border bg-muted/40 p-2 text-xs">
                        <div className="mb-1 font-medium">Manual follow-ups (OAuth + auth lib):</div>
                        <ul className="list-disc space-y-1 pl-4 text-muted-foreground">
                          {list.map((it, i) => <li key={i}>{it}</li>)}
                        </ul>
                      </div>
                    ) : null;
                  })()}
                </div>
              ) : codemodInfo?.status === 'running' ? (
                <div className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" /> Repointing… watch the run stream →
                </div>
              ) : (
                <div className="space-y-2">
                  {codemodInfo?.status === 'blocked' && codemodInfo?.message && (
                    <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{codemodInfo.message}
                    </div>
                  )}
                  <p className="text-sm text-muted-foreground">
                    {det?.situation === 'own'
                      ? 'Situation A: keys are unchanged — this just records the auth-lib / OAuth follow-ups.'
                      : det?.archetype === 'tanstack_ssr'
                        ? 'Set VITE_SUPABASE_* / SUPABASE_* on the Vercel project (env-only; generated code untouched).'
                        : 'Rewrite the hardcoded Supabase URL + publishable key in client.ts and push branch atlas/migrate.'}
                  </p>
                  <Button onClick={() => codemodMut.mutate()} disabled={codemodMut.isPending}>
                    {codemodMut.isPending
                      ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Repointing…</>
                      : <><Wand2 className="mr-2 h-4 w-4" />Repoint app</>}
                  </Button>
                </div>
              )}
            </div>
          )}

          {codemodInfo?.status === 'done' && (
            <div className="mt-4 space-y-3 rounded-md border p-4">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Rocket className="h-4 w-4" /> Deploy — Vercel + verify
              </div>
              {(() => {
                const dep = deployInfo?.artifacts as
                  | { url?: string; target?: string; smoke?: { boots?: boolean; status?: number };
                      smoke_checklist?: string[] }
                  | undefined;
                if (deployInfo?.status === 'running') {
                  return (
                    <div className="flex items-center gap-2 text-sm text-muted-foreground">
                      <Loader2 className="h-4 w-4 animate-spin" /> Deploying… watch the run stream →
                    </div>
                  );
                }
                if (deployInfo?.status === 'done') {
                  return (
                    <div className="space-y-3">
                      <div className="flex flex-wrap items-center gap-2 text-sm">
                        {dep?.smoke?.boots
                          ? <CheckCircle2 className="h-4 w-4 text-green-600" />
                          : <AlertTriangle className="h-4 w-4 text-amber-600" />}
                        <span className="font-medium">
                          {dep?.target === 'production' ? 'Production' : 'Preview'} deployment
                        </span>
                        {dep?.url && (
                          <a href={dep.url} target="_blank" rel="noreferrer"
                             className="inline-flex items-center gap-1 text-blue-600 hover:underline">
                            {dep.url.replace('https://', '')} <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                        <span className="text-muted-foreground">
                          {dep?.smoke?.boots ? '· boots ✓' : `· did not boot (status ${dep?.smoke?.status ?? '—'})`}
                        </span>
                      </div>

                      {dep?.smoke_checklist && dep.smoke_checklist.length > 0 && (
                        <div className="rounded border bg-muted/40 p-2 text-xs">
                          <div className="mb-1 font-medium">Smoke-test checklist (verify manually):</div>
                          <ul className="list-disc space-y-1 pl-4 text-muted-foreground">
                            {dep.smoke_checklist.map((it, i) => <li key={i}>{it}</li>)}
                          </ul>
                        </div>
                      )}

                      {deployInfo?.rolled_back ? (
                        <div className="flex items-center gap-2 text-sm text-amber-700 dark:text-amber-400">
                          <Undo2 className="h-4 w-4" /> Rolled back — production alias unchanged.
                        </div>
                      ) : m.target?.vercel_production_url ? (
                        <div className="flex items-center gap-2 text-sm text-green-700 dark:text-green-400">
                          <CheckCircle2 className="h-4 w-4" /> Live in production.
                        </div>
                      ) : (
                        <div className="flex items-center gap-2">
                          <Button onClick={() => goLiveMut.mutate()} disabled={goLiveMut.isPending || deployMut.isPending}>
                            {goLiveMut.isPending
                              ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Going live…</>
                              : <><Rocket className="mr-2 h-4 w-4" />Go live (production)</>}
                          </Button>
                          <Button variant="outline" onClick={() => rollbackMut.mutate()} disabled={rollbackMut.isPending}>
                            <Undo2 className="mr-2 h-4 w-4" />Rollback
                          </Button>
                          <Button variant="ghost" onClick={() => deployMut.mutate()} disabled={deployMut.isPending}>
                            {deployMut.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <RefreshCw className="mr-2 h-4 w-4" />}
                            Re-deploy preview
                          </Button>
                        </div>
                      )}
                    </div>
                  );
                }
                return (
                  <div className="space-y-2">
                    {deployInfo?.status === 'blocked' && deployInfo?.message && (
                      <div className="flex items-start gap-2 rounded border border-red-300 bg-red-50 p-2 text-xs text-red-700 dark:border-red-800 dark:bg-red-950 dark:text-red-300">
                        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{deployInfo.message}
                      </div>
                    )}
                    <p className="text-sm text-muted-foreground">
                      Run <code>vercel deploy</code> in a VM to ship a preview, then smoke-test it before go-live.
                    </p>
                    <Button onClick={() => deployMut.mutate()} disabled={deployMut.isPending}>
                      {deployMut.isPending
                        ? <><Loader2 className="mr-2 h-4 w-4 animate-spin" />Deploying…</>
                        : <><Rocket className="mr-2 h-4 w-4" />Deploy preview</>}
                    </Button>
                  </div>
                );
              })()}
            </div>
          )}

          {!det && !detecting && detectInfo?.status !== 'blocked' && (
            <p className="text-sm text-muted-foreground">Detect hasn&apos;t run yet.</p>
          )}
        </main>

        {/* Right: live run stream */}
        <aside className="w-[36%] shrink-0 border-l">
          <RunStreamPane text={text} rows={rows} streaming={streaming} />
        </aside>
      </div>
    </div>
  );
}
