'use client';

/**
 * Settings › Document lifecycle — the workspace's version labels, document stages, and GitHub mirror.
 *
 * - Version labels (dev / qa / production …): each label sits on ONE version of a document; protected
 *   labels can only be moved by a human.
 * - Stages: add any time; each maps to a built-in phase (Editing / Review / Rework / Approved for build /
 *   Building / Done), which decides what the stage permits — so gates keep working.
 * - GitHub mirror: published versions are committed to a repo as markdown; the commit SHA shows in History.
 *
 * Editing is for the workspace owner or an admin (the API enforces it).
 */

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { toast } from 'sonner';
import { Lock, Plus, Trash2, GitBranch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { SettingsHeader } from '@/components/settings/settings-header';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';

type Label = { key: string; name: string; color: string; protected: boolean };
type Stage = { key: string; name: string; color: string; phase: string };
type Mirror = { repo_full_name: string; branch: string; base_path: string; enabled: boolean } | null;

const PHASES: { key: string; label: string; hint: string }[] = [
  { key: 'editing', label: 'Editing', hint: 'Authors and agents can edit' },
  { key: 'review', label: 'Review', hint: 'Waiting on reviewers' },
  { key: 'rework', label: 'Rework', hint: 'Sent back with changes requested' },
  { key: 'approved', label: 'Approved for build', hint: 'Locked; agents may claim the work' },
  { key: 'building', label: 'Building', hint: 'Being implemented' },
  { key: 'done', label: 'Done', hint: 'Implemented and closed' },
];

async function run(fn: () => Promise<unknown>, ok: string, refetch: () => void) {
  try { await fn(); toast.success(ok); refetch(); } catch (e) { toast.error(e instanceof Error ? e.message : 'Something went wrong'); }
}

export default function DocumentLifecyclePage() {
  const { slug } = useParams<{ slug: string }>();
  const labels = useApi<Label[]>(`/workspaces/${slug}/version-labels`);
  const stages = useApi<Stage[]>(`/workspaces/${slug}/document-stages`);
  const mirror = useApi<Mirror>(`/workspaces/${slug}/github-doc-mirror`);

  const [labelName, setLabelName] = useState('');
  const [labelColor, setLabelColor] = useState('#3B82F6');
  const [labelProtected, setLabelProtected] = useState(false);
  const [stageName, setStageName] = useState('');
  const [stagePhase, setStagePhase] = useState('review');
  const [stageColor, setStageColor] = useState('#8B5CF6');
  const [repo, setRepo] = useState<string | null>(null);
  const [branch, setBranch] = useState<string | null>(null);
  const [basePath, setBasePath] = useState<string | null>(null);

  const m = mirror.data;
  const repoVal = repo ?? m?.repo_full_name ?? '';
  const branchVal = branch ?? m?.branch ?? 'main';
  const pathVal = basePath ?? m?.base_path ?? 'docs/atlas';

  return (
    <div>
    <SettingsHeader
      title="Document lifecycle"
      description="The labels that mark which version of a document is live where, and the stages a document moves through."
    />
    <div className="space-y-10">
      {/* ── Version labels ─────────────────────────────────────────────── */}
      <section className="space-y-3">
        <div>
          <h2 className="text-[15px] font-semibold">Version labels</h2>
          <p className="text-[13px] text-muted-foreground">
            Mark which version of a document is in dev, qa or production. A label sits on one version per
            document — putting it on a new version moves it. Protected labels can only be moved by a human.
          </p>
        </div>
        <div className="divide-y rounded-lg border">
          {(labels.data ?? []).map((l) => (
            <div key={l.key} className="flex items-center gap-3 px-3 py-2">
              <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: l.color }} />
              <span className="flex-1 text-sm font-medium">{l.name}</span>
              <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <input type="checkbox" checked={l.protected}
                  onChange={(e) => run(() => apiFetch(`/workspaces/${slug}/version-labels/${l.key}`, { method: 'PATCH', body: JSON.stringify({ protected: e.target.checked }) }),
                    e.target.checked ? `${l.name} is now protected` : `${l.name} is no longer protected`, labels.refetch)} />
                <Lock className="h-3 w-3" /> Protected
              </label>
              <Button variant="ghost" size="sm" className="h-7 w-7 p-0" title={`Delete ${l.name}`}
                onClick={() => run(() => apiFetch(`/workspaces/${slug}/version-labels/${l.key}`, { method: 'DELETE' }), `Deleted ${l.name}`, labels.refetch)}>
                <Trash2 className="h-3.5 w-3.5" />
              </Button>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input value={labelName} onChange={(e) => setLabelName(e.target.value)} placeholder="New label, e.g. staging" className="h-8 w-56" />
          <input type="color" value={labelColor} onChange={(e) => setLabelColor(e.target.value)} className="h-8 w-10 rounded border" title="Color" />
          <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <input type="checkbox" checked={labelProtected} onChange={(e) => setLabelProtected(e.target.checked)} /> Protected
          </label>
          <Button size="sm" className="h-8 gap-1" disabled={!labelName.trim()}
            onClick={() => run(() => apiFetch(`/workspaces/${slug}/version-labels`, { method: 'POST', body: JSON.stringify({ name: labelName.trim(), color: labelColor, protected: labelProtected }) }),
              `Added ${labelName.trim()}`, () => { setLabelName(''); labels.refetch(); })}>
            <Plus className="h-3.5 w-3.5" /> Add label
          </Button>
        </div>
      </section>

      {/* ── Stages ─────────────────────────────────────────────────────── */}
      <section className="space-y-3">
        <div>
          <h2 className="text-[15px] font-semibold">Document stages</h2>
          <p className="text-[13px] text-muted-foreground">
            Add stages any time (e.g. “Legal Review”, “Ready for Code”). Each belongs to a phase, which decides what
            it permits. Documents move freely between stages of the same phase; moving to another phase goes through
            submit / approve / request changes, so approvals stay human.
          </p>
        </div>
        <div className="space-y-3">
          {PHASES.map((ph) => {
            const inPhase = (stages.data ?? []).filter((s) => s.phase === ph.key);
            return (
              <div key={ph.key} className="rounded-lg border">
                <div className="flex items-baseline justify-between border-b bg-muted/40 px-3 py-1.5">
                  <span className="text-[12.5px] font-semibold">{ph.label}</span>
                  <span className="text-[11px] text-muted-foreground">{ph.hint}</span>
                </div>
                {inPhase.map((st) => (
                  <div key={st.key} className="flex items-center gap-3 px-3 py-1.5">
                    <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: st.color }} />
                    <span className="flex-1 text-sm">{st.name}</span>
                    <Button variant="ghost" size="sm" className="h-7 w-7 p-0" title={inPhase.length <= 1 ? 'Each phase needs one stage' : `Delete ${st.name}`}
                      disabled={inPhase.length <= 1}
                      onClick={() => run(() => apiFetch(`/workspaces/${slug}/document-stages/${st.key}`, { method: 'DELETE' }), `Deleted ${st.name}`, stages.refetch)}>
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </div>
                ))}
              </div>
            );
          })}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Input value={stageName} onChange={(e) => setStageName(e.target.value)} placeholder="New stage, e.g. Ready for Code" className="h-8 w-60" />
          <select value={stagePhase} onChange={(e) => setStagePhase(e.target.value)} className="h-8 rounded-md border bg-background px-2 text-sm">
            {PHASES.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </select>
          <input type="color" value={stageColor} onChange={(e) => setStageColor(e.target.value)} className="h-8 w-10 rounded border" title="Color" />
          <Button size="sm" className="h-8 gap-1" disabled={!stageName.trim()}
            onClick={() => run(() => apiFetch(`/workspaces/${slug}/document-stages`, { method: 'POST', body: JSON.stringify({ name: stageName.trim(), phase: stagePhase, color: stageColor }) }),
              `Added ${stageName.trim()}`, () => { setStageName(''); stages.refetch(); })}>
            <Plus className="h-3.5 w-3.5" /> Add stage
          </Button>
        </div>
      </section>

      {/* ── GitHub mirror ──────────────────────────────────────────────── */}
      <section className="space-y-3">
        <div>
          <h2 className="flex items-center gap-1.5 text-[15px] font-semibold"><GitBranch className="h-4 w-4" /> GitHub mirror</h2>
          <p className="text-[13px] text-muted-foreground">
            Each time a document&apos;s live version changes, Atlas commits it as markdown to this repo and records the
            commit SHA on that version (shown in History). One-way: edits made in GitHub don&apos;t flow back. The
            workspace&apos;s GitHub App needs <strong>Contents: Read &amp; write</strong> on the repo.
          </p>
        </div>
        <div className="grid gap-2 sm:grid-cols-3">
          <Input value={repoVal} onChange={(e) => setRepo(e.target.value)} placeholder="owner/repo" className="h-8" />
          <Input value={branchVal} onChange={(e) => setBranch(e.target.value)} placeholder="branch" className="h-8" />
          <Input value={pathVal} onChange={(e) => setBasePath(e.target.value)} placeholder="folder, e.g. docs/atlas" className="h-8" />
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" className="h-8" disabled={!/^[\w.-]+\/[\w.-]+$/.test(repoVal)}
            onClick={() => run(() => apiFetch(`/workspaces/${slug}/github-doc-mirror`, { method: 'PUT', body: JSON.stringify({ repo_full_name: repoVal, branch: branchVal, base_path: pathVal, enabled: true }) }),
              'GitHub mirror saved', mirror.refetch)}>
            {m ? 'Save' : 'Turn on mirror'}
          </Button>
          {m && (
            <Button size="sm" variant="outline" className="h-8"
              onClick={() => run(() => apiFetch(`/workspaces/${slug}/github-doc-mirror`, { method: 'DELETE' }), 'GitHub mirror turned off',
                () => { setRepo(null); setBranch(null); setBasePath(null); mirror.refetch(); })}>
              Turn off
            </Button>
          )}
          {m && <span className="text-xs text-muted-foreground">Mirroring to <code>{m.repo_full_name}</code> · {m.branch} · {m.base_path}/</span>}
        </div>
      </section>
    </div>
    </div>
  );
}
