'use client';

/**
 * Settings › Tracks & phases (docs/agent-loop-plan.md, step 1).
 *
 * A track (mobile, backend, docs …) decides the phases an issue goes through: who owns each phase (an agent
 * role, a named agent or a person), what it produces (an artifact or a check) and the command it runs when
 * handed to. Each project follows a default track; on an issue a person can pick another track or customize
 * its phases. Editing is for the workspace owner or an admin (the API enforces it).
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'next/navigation';
import { toast } from 'sonner';
import { ArrowRight, Pencil, Plus, Star, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { phaseKey, type Phase, type PhaseSuggestions, type Track } from '@/lib/phases';
import { PhaseEditor, phasesForSave, phasesProblem, type EditablePhase } from '@/components/tracks/phase-editor';

interface Project { id: string; owner: string | null; name: string; default_track_id: string | null }
interface TracksPayload {
  tracks: Track[]; builtin_phases: Phase[]; suggestions: PhaseSuggestions; projects: Project[];
  /** After this many rounds a failed check waits for a person (0 = never ask). Step 3. */
  round_check_in_after?: number;
}
const ROUND_LIMITS = [1, 2, 3, 4, 5, 6, 8, 10];

const errText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

function PhaseFlow({ phases }: { phases: Phase[] }) {
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[13px]">
      {phases.map((p, i) => (
        <span key={p.key} className="inline-flex items-center gap-1.5">
          {i > 0 && <ArrowRight aria-hidden className="h-3 w-3 text-muted-foreground" />}
          <span className="font-medium">{p.label}</span>
        </span>
      ))}
    </span>
  );
}

export default function TracksPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, refetch } = useApi<TracksPayload>(`/workspaces/${slug}/tracks`);
  const tracks = data?.tracks ?? [];
  const projects = data?.projects ?? [];
  const defaultTrack = tracks.find((t) => t.is_default) ?? null;

  const [selectedId, setSelectedId] = useState<string | null>(null);
  const selected = tracks.find((t) => t.id === selectedId) ?? tracks[0] ?? null;
  const [draft, setDraft] = useState<EditablePhase[]>([]);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState('');
  const [busy, setBusy] = useState(false);
  // Keep keyboard focus in the editor when the control that had it goes away (Make default, rename, delete).
  const renameRef = useRef<HTMLButtonElement>(null);
  const tracksRef = useRef<HTMLDivElement>(null);
  const focusRename = () => requestAnimationFrame(() => renameRef.current?.focus());

  // The editor works on a copy of the selected track's phases. It resets when another track is picked or that
  // track's saved phases change, not on every refetch, so unsaved edits survive saving something else here.
  const savedPhases = selected ? JSON.stringify(selected.phases) : '';
  useEffect(() => { setDraft(selected ? selected.phases.map((p) => ({ ...p })) : []); }, [selected?.id, savedPhases]);
  useEffect(() => { setRenaming(null); }, [selected?.id]);
  const dirty = useMemo(() => !!selected && JSON.stringify(phasesForSave(draft)) !== JSON.stringify(selected.phases), [draft, selected]);
  const problem = phasesProblem(draft);

  const projectCount = (t: Track) => projects.filter((p) => (p.default_track_id ?? defaultTrack?.id) === t.id).length;

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast.success(ok); await refetch(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };

  const createTrack = () => {
    const label = newName.trim();
    if (!label) return;
    const key = phaseKey(label, tracks.map((t) => t.key));
    void act(async () => {
      const t = await apiFetch<Track>(`/workspaces/${slug}/tracks`, { method: 'POST', body: JSON.stringify({ key, label }) });
      setSelectedId(t.id); setCreating(false); setNewName('');
    }, `Added the ${label} track`);
  };

  return (
    <div className="space-y-10">
      <section className="space-y-3">
        <div className="flex items-start gap-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold">Tracks &amp; phases</h2>
            <p className="text-[13px] text-muted-foreground">
              A track decides the phases an issue goes through. Each project follows a default track; on an issue, a
              person can pick another track or customize its phases.
            </p>
          </div>
          <Button size="sm" variant="outline" className="h-8 gap-1" onClick={() => setCreating(true)}>
            <Plus aria-hidden className="h-3.5 w-3.5" /> New track
          </Button>
        </div>

        {creating && (
          <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); createTrack(); }}>
            <Input autoFocus value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="Track name, e.g. Mobile"
              aria-label="New track name" className="h-8 w-60" />
            <Button type="submit" size="sm" className="h-8" disabled={!newName.trim() || busy}>Add track</Button>
            <Button type="button" size="sm" variant="ghost" className="h-8" onClick={() => { setCreating(false); setNewName(''); }}>Cancel</Button>
            <span className="text-[12px] text-muted-foreground">It starts as Implement → Review; change its phases below.</span>
          </form>
        )}

        <div ref={tracksRef} role="group" aria-label="Tracks" className="divide-y overflow-hidden rounded-lg border bg-card">
          {tracks.length === 0 && <p className="px-3 py-3 text-[13px] text-muted-foreground">No tracks yet.</p>}
          {tracks.map((t) => {
            const on = selected?.id === t.id;
            const n = projectCount(t);
            return (
              <button key={t.id} type="button" aria-pressed={on} onClick={() => setSelectedId(t.id)}
                className={cn('grid w-full grid-cols-[170px_minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5 text-left outline-none transition-colors hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                  on && 'bg-primary/[0.06]')}>
                <span className="flex min-w-0 items-center gap-2">
                  <span className="truncate text-sm font-semibold">{t.label}</span>
                  {t.is_default && <span className="shrink-0 rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-foreground">Default</span>}
                </span>
                <PhaseFlow phases={t.phases} />
                <span className={cn('text-[12px]', on ? 'text-foreground/75' : 'text-muted-foreground')}>{n} project{n === 1 ? '' : 's'}</span>
              </button>
            );
          })}
        </div>

        {selected && (
          <div className="overflow-hidden rounded-lg border bg-card">
            <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2.5">
              {renaming !== null ? (
                <form className="flex items-center gap-2" onSubmit={(e) => {
                  e.preventDefault();
                  const label = renaming.trim();
                  if (label) void act(async () => { await apiFetch(`/workspaces/${slug}/tracks/${selected.id}`, { method: 'PATCH', body: JSON.stringify({ label }) }); setRenaming(null); focusRename(); }, 'Renamed');
                }}>
                  <Input autoFocus value={renaming} onChange={(e) => setRenaming(e.target.value)} aria-label="Track name" className="h-8 w-56" />
                  <Button type="submit" size="sm" className="h-8" disabled={!renaming.trim() || busy}>Save</Button>
                  <Button type="button" size="sm" variant="ghost" className="h-8" onClick={() => { setRenaming(null); focusRename(); }}>Cancel</Button>
                </form>
              ) : (
                <>
                  <h3 className="text-[14px] font-semibold">{selected.label}</h3>
                  <code className="text-[12px] text-muted-foreground">{selected.key}</code>
                </>
              )}
              <span className="ml-auto flex items-center gap-1">
                {!selected.is_default && (
                  <Button size="sm" variant="ghost" className="h-8 gap-1.5" disabled={busy}
                    onClick={() => act(async () => { await apiFetch(`/workspaces/${slug}/tracks/${selected.id}`, { method: 'PATCH', body: JSON.stringify({ is_default: true }) }); focusRename(); }, `${selected.label} is now the default track`)}>
                    <Star aria-hidden className="h-3.5 w-3.5" /> Make default
                  </Button>
                )}
                {renaming === null && (
                  <Button ref={renameRef} size="sm" variant="ghost" className="h-8 gap-1.5" onClick={() => setRenaming(selected.label)}>
                    <Pencil aria-hidden className="h-3.5 w-3.5" /> Rename
                  </Button>
                )}
                <Button size="sm" variant="ghost" className="h-8 gap-1.5" disabled={busy || selected.is_default}
                  title={selected.is_default ? 'Make another track the default first' : undefined}
                  onClick={() => act(async () => {
                    await apiFetch(`/workspaces/${slug}/tracks/${selected.id}`, { method: 'DELETE' });
                    setSelectedId(null);
                    requestAnimationFrame(() => tracksRef.current?.querySelector<HTMLButtonElement>('button')?.focus());
                  }, `Deleted the ${selected.label} track`)}>
                  <Trash2 aria-hidden className="h-3.5 w-3.5" /> Delete
                </Button>
              </span>
            </div>
            <PhaseEditor value={draft} onChange={setDraft} showAuto suggestions={data?.suggestions} />
            <div className="flex flex-wrap items-center gap-2 border-t px-3 py-2.5">
              <span className="text-[12px] text-muted-foreground">{problem ?? 'Issues already in a round keep the phases they started with.'}</span>
              <span className="ml-auto flex items-center gap-2">
                {dirty && <Button size="sm" variant="ghost" className="h-8" onClick={() => setDraft(selected.phases.map((p) => ({ ...p })))}>Discard</Button>}
                <Button size="sm" className="h-8" disabled={!dirty || !!problem || busy}
                  onClick={() => act(() => apiFetch(`/workspaces/${slug}/tracks/${selected.id}/phases`, { method: 'PUT', body: JSON.stringify({ phases: phasesForSave(draft) }) }), `Saved the ${selected.label} phases`)}>
                  Save phases
                </Button>
              </span>
            </div>
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="text-[15px] font-semibold">Project defaults</h2>
          <p className="text-[13px] text-muted-foreground">
            The track each project&apos;s issues follow, unless an issue picks another one.
          </p>
        </div>
        <div className="divide-y overflow-hidden rounded-lg border bg-card">
          {projects.length === 0 && <p className="px-3 py-3 text-[13px] text-muted-foreground">No projects in this workspace yet.</p>}
          {projects.map((p) => (
            <div key={p.id} className="flex items-center gap-3 px-3 py-2">
              <span className="min-w-0 flex-1 truncate text-sm font-medium">{p.name}</span>
              <select aria-label={`Track for ${p.name}`} value={p.default_track_id ?? ''} disabled={busy || !p.owner}
                className="h-8 rounded-md border bg-background px-2 text-sm"
                onChange={(e) => act(() => apiFetch(`/repos/${p.owner}/${p.name}/default-track`, { method: 'PUT', body: JSON.stringify({ track_id: e.target.value || null }) }),
                  `${p.name} now follows ${tracks.find((t) => t.id === e.target.value)?.label ?? 'the workspace default'}`)}>
                <option value="">Workspace default{defaultTrack ? ` (${defaultTrack.label})` : ''}</option>
                {tracks.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
              </select>
            </div>
          ))}
        </div>
      </section>

      <section aria-labelledby="rounds-heading" className="space-y-3">
        <div>
          <h2 id="rounds-heading" className="text-[15px] font-semibold">Rounds</h2>
          <p className="text-[13px] text-muted-foreground">How far agents loop on their own.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 rounded-lg border bg-card px-3 py-3 text-[13px]">
          <span>A failed check sends the work back to the agents for another round.</span>
          <label className="inline-flex items-center gap-2">
            <span>After</span>
            <select aria-label="Rounds before asking a person" value={String(data?.round_check_in_after ?? 3)} disabled={busy || !data}
              className="h-8 rounded-md border bg-background px-2 text-sm"
              onChange={(e) => {
                const v = Number(e.target.value);
                void act(() => apiFetch(`/workspaces/${slug}/tracks/settings`, { method: 'PATCH', body: JSON.stringify({ round_check_in_after: v }) }),
                  v === 0 ? 'Agents keep going round without asking' : `A person is asked after ${v} round${v === 1 ? '' : 's'}`);
              }}>
              {ROUND_LIMITS.map((n) => <option key={n} value={n}>{n}</option>)}
              <option value="0">never ask</option>
            </select>
          </label>
          <span>{(data?.round_check_in_after ?? 3) === 0 ? '— agents never wait for a person.' : 'rounds, wait for the accountable person before starting the next one.'}</span>
        </div>
      </section>
    </div>
  );
}
