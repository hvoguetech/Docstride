'use client';

/**
 * Settings › Tracks & phases (docs/agent-loop-plan.md, step 1).
 *
 * A track (mobile, backend, docs …) decides the phases an issue goes through: who owns each phase (an agent
 * role, a named agent or a person), what it produces (an artifact or a check) and the command it runs when
 * handed to. Each project follows a default track; on an issue a person can pick another track or customize
 * its phases. Editing is for the workspace owner or an admin (the API enforces it).
 *
 * Hierarchy (§2.3, phase 2): a track can extend another (one level). Its phases start as the parent's; the
 * editor marks each as from the parent, changed or added here, and lists the parent's phases it removed.
 * Child tracks are listed under their parent.
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import { useParams } from 'next/navigation';
import { toast } from 'sonner';
import { AlertTriangle, ArrowRight, CornerDownRight, GitFork, Pencil, Plus, Star, Trash2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { phaseKey, trackName, type Phase, type PhaseSource, type PhaseSuggestions, type Track } from '@/lib/phases';
import { PhaseEditor, phasesForSave, phasesProblem, type EditablePhase } from '@/components/tracks/phase-editor';

interface Project { id: string; owner: string | null; name: string; default_track_id: string | null }
interface TracksPayload {
  tracks: Track[]; builtin_phases: Phase[]; suggestions: PhaseSuggestions; projects: Project[];
  /** After this many rounds a failed check waits for a person (0 = never ask). Step 3. */
  round_check_in_after?: number;
}
const ROUND_LIMITS = [1, 2, 3, 4, 5, 6, 8, 10];

const errText = (e: unknown) => (e instanceof Error ? e.message : 'Something went wrong');

function PhaseFlow({ phases, sources }: { phases: Phase[]; sources?: PhaseSource[] }) {
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[13px]">
      {phases.map((p, i) => (
        <span key={p.key} className="inline-flex items-center gap-1.5">
          {i > 0 && <ArrowRight aria-hidden className="h-3 w-3 text-muted-foreground" />}
          <span className="font-medium">{p.label}</span>
          {/* On a track that extends another: a dot for a phase changed (amber) or added (primary) here. */}
          {sources?.[i] === 'changed' && <span title="Changed from the parent" className="-ml-0.5 h-1.5 w-1.5 rounded-full bg-amber-500"><span className="sr-only">(changed)</span></span>}
          {sources?.[i] === 'added' && <span title="Added here" className="-ml-0.5 h-1.5 w-1.5 rounded-full bg-primary"><span className="sr-only">(added here)</span></span>}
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
  const [newParent, setNewParent] = useState('');
  const [busy, setBusy] = useState(false);
  // Keep keyboard focus in the editor when the control that had it goes away (Make default, rename, delete).
  const renameRef = useRef<HTMLButtonElement>(null);
  const tracksRef = useRef<HTMLDivElement>(null);
  const focusRename = () => requestAnimationFrame(() => renameRef.current?.focus());

  // The editor works on a copy of the selected track's phases. It resets when another track is picked or that
  // track's saved phases change, not on every refetch, so unsaved edits survive saving something else here.
  // `resetN` forces a reset when the person asks for the saved version ("Reload their version").
  const [resetN, setResetN] = useState(0);
  const savedPhases = selected ? JSON.stringify(selected.phases) : '';
  useEffect(() => { setDraft(selected ? selected.phases.map((p) => ({ ...p })) : []); }, [selected?.id, savedPhases, resetN]);
  useEffect(() => { setRenaming(null); }, [selected?.id]);
  // Someone else saved this track while the editor was open: Save phases got a 409 (`track_changed`). The
  // banner keeps the person's edits and pauses Save until they reload the saved version or save over it.
  const [staleTrackId, setStaleTrackId] = useState<string | null>(null);
  const stale = !!selected && staleTrackId === selected.id;
  useEffect(() => { setStaleTrackId(null); }, [selected?.id]);
  const dirty = useMemo(() => !!selected && JSON.stringify(phasesForSave(draft)) !== JSON.stringify(selected.phases), [draft, selected]);
  const problem = phasesProblem(draft);

  const projectCount = (t: Track) => projects.filter((p) => (p.default_track_id ?? defaultTrack?.id) === t.id).length;
  // Parents first, each followed by the tracks that extend it (one level).
  const ordered = useMemo(() => {
    const ids = new Set(tracks.map((t) => t.id));
    const tops = tracks.filter((t) => !t.parent_track_id || !ids.has(t.parent_track_id));
    return tops.flatMap((t) => [t, ...tracks.filter((c) => c.parent_track_id === t.id)]);
  }, [tracks]);
  // Tracks another can extend: those that don't extend one themselves.
  const parents = (self?: Track) => tracks.filter((t) => !t.parent_track_id && t.id !== self?.id);
  const parentOf = (t: Track | null) => (t?.parent_track_id ? tracks.find((x) => x.id === t.parent_track_id) ?? null : null);
  const parent = parentOf(selected);
  const kids = selected?.children ?? [];

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await fn(); toast.success(ok); await refetch(); } catch (e) { toast.error(errText(e)); } finally { setBusy(false); }
  };

  // Save the phases the editor shows. The track's version stamp goes with the save, so the API can tell this
  // copy is old. `overwrite` ("Save mine anyway") re-reads the stamp first: a third change in the meantime is
  // still caught, and only what the person has seen is replaced.
  const savePhases = async (overwrite = false) => {
    if (!selected) return;
    setBusy(true);
    try {
      const expected = overwrite
        ? (await apiFetch<TracksPayload>(`/workspaces/${slug}/tracks`)).tracks.find((t) => t.id === selected.id)?.updated_at
        : selected.updated_at;
      await apiFetch(`/workspaces/${slug}/tracks/${selected.id}/phases`, {
        method: 'PUT', body: JSON.stringify({ phases: phasesForSave(draft), expected_updated_at: expected ?? undefined }),
      });
      setStaleTrackId(null);
      toast.success(`Saved the ${selected.label} phases`);
      await refetch();
    } catch (e) {
      if ((e as Error & { code?: string }).code === 'track_changed') setStaleTrackId(selected.id);
      else toast.error(errText(e));
    } finally { setBusy(false); }
  };
  // "Reload their version": drop the person's unsaved edits and show what is saved now.
  const reloadSaved = async () => {
    setBusy(true);
    try { await refetch(); setStaleTrackId(null); setResetN((n) => n + 1); } finally { setBusy(false); }
  };

  const createTrack = () => {
    const label = newName.trim();
    if (!label) return;
    const key = phaseKey(label, tracks.map((t) => t.key));
    void act(async () => {
      const t = await apiFetch<Track>(`/workspaces/${slug}/tracks`, { method: 'POST', body: JSON.stringify({ key, label, parent_track_id: newParent || null }) });
      setSelectedId(t.id); setCreating(false); setNewName(''); setNewParent('');
    }, `Added the ${label} track`);
  };

  return (
    <div className="space-y-10">
      <section className="space-y-3">
        <div className="flex items-start gap-4">
          <div className="min-w-0 flex-1">
            <h2 className="text-[15px] font-semibold">Tracks &amp; phases</h2>
            <p className="text-[13px] text-foreground/70">
              A track decides the phases an issue goes through. A track can extend another and change only what
              differs. Each project follows a default track; on an issue, a person can pick another track or customize
              its phases.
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
            <label className="inline-flex items-center gap-2 text-[13px] text-muted-foreground">
              Extends
              <select aria-label="Extends" value={newParent} onChange={(e) => setNewParent(e.target.value)} className="h-8 rounded-md border bg-background px-2 text-sm text-foreground">
                <option value="">Nothing</option>
                {parents().map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
              </select>
            </label>
            <Button type="submit" size="sm" className="h-8" disabled={!newName.trim() || busy}>Add track</Button>
            <Button type="button" size="sm" variant="ghost" className="h-8" onClick={() => { setCreating(false); setNewName(''); setNewParent(''); }}>Cancel</Button>
            <span className="text-[12px] text-muted-foreground">
              {newParent ? `It starts with ${tracks.find((t) => t.id === newParent)?.label}’s phases; change them below.` : 'It starts as Implement → Review; change its phases below.'}
            </span>
          </form>
        )}

        <div ref={tracksRef} role="group" aria-label="Tracks" className="divide-y overflow-hidden rounded-lg border bg-card">
          {tracks.length === 0 && <p className="px-3 py-3 text-[13px] text-muted-foreground">No tracks yet.</p>}
          {ordered.map((t) => {
            const on = selected?.id === t.id;
            const n = projectCount(t);
            const ext = t.children?.length ?? 0;
            const child = !!parentOf(t);
            return (
              <button key={t.id} type="button" aria-pressed={on} onClick={() => setSelectedId(t.id)}
                aria-label={child ? `${t.label}, extends ${parentOf(t)?.label}` : undefined}
                className={cn('grid w-full grid-cols-[170px_minmax(0,1fr)_auto] items-center gap-3 px-3 py-2.5 text-left outline-none transition-colors hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                  on && 'bg-primary/[0.06]')}>
                <span className={cn('flex min-w-0 items-center gap-2', child && 'pl-4')}>
                  {child && <CornerDownRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
                  <span className="truncate text-sm font-semibold">{t.label}</span>
                  {t.is_default && <span className="shrink-0 rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-foreground">Default</span>}
                </span>
                <PhaseFlow phases={t.phases} sources={child ? t.phase_sources : undefined} />
                <span className={cn('text-[12px]', on ? 'text-foreground/75' : 'text-muted-foreground')}>
                  {n} project{n === 1 ? '' : 's'}{ext > 0 && ` · ${ext} extend it`}
                </span>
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
              <label className="ml-2 inline-flex items-center gap-2 text-[13px] text-muted-foreground"
                title={kids.length ? `${kids.map((k) => k.label).join(' and ')} extend ${selected.label}, so it can’t extend another` : undefined}>
                Extends
                <select aria-label="Extends" value={selected.parent_track_id ?? ''} disabled={busy || kids.length > 0}
                  className="h-8 rounded-md border bg-background px-2 text-sm text-foreground disabled:opacity-60"
                  onChange={(e) => {
                    const id = e.target.value || null;
                    const to = tracks.find((t) => t.id === id);
                    void act(() => apiFetch(`/workspaces/${slug}/tracks/${selected.id}`, { method: 'PATCH', body: JSON.stringify({ parent_track_id: id }) }),
                      to ? `${selected.label} now extends ${to.label} — its phases are unchanged` : `${selected.label} no longer extends a track — its phases are its own now`);
                  }}>
                  <option value="">Nothing</option>
                  {parents(selected).map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
              </label>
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
            {parent && (
              <p className="flex items-start gap-2 border-b bg-primary/[0.03] px-3 py-2 text-[12.5px] text-muted-foreground">
                <GitFork aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                Starts with {parent.label}’s phases. Change a phase to override it here, add phases, or remove one — whatever you leave alone keeps following {parent.label}.
              </p>
            )}
            {stale && (
              <div role="alert" className="flex items-start gap-2.5 border-b border-amber-500/40 bg-amber-500/10 px-3 py-2.5">
                <AlertTriangle aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                <div className="min-w-0 flex-1 space-y-2">
                  <div>
                    <p className="text-[13px] font-semibold">Someone else changed this track while you were editing it.</p>
                    <p className="text-[12.5px] text-foreground/75">Your edits are still here. Reload to see their version, or save yours over it.</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" className="h-8" disabled={busy} onClick={() => void reloadSaved()}>Reload their version</Button>
                    <Button size="sm" variant="outline" className="h-8" disabled={busy} onClick={() => void savePhases(true)}>Save mine anyway</Button>
                  </div>
                </div>
              </div>
            )}
            <PhaseEditor value={draft} onChange={setDraft} showAuto suggestions={data?.suggestions}
              origin={parent ? { label: parent.label, phases: parent.phases } : undefined} />
            <div className="flex flex-wrap items-center gap-2 border-t px-3 py-2.5">
              <span className="text-[12px] text-muted-foreground">
                {stale ? 'Save is paused until you choose.' : problem ?? (parent ? `Only ${selected.label} changes. Issues already in a round keep the phases they started with.`
                  : kids.length ? <><strong className="font-semibold text-foreground">{kids.map((k) => k.label).join(' and ')} extend{kids.length === 1 ? 's' : ''} {selected.label}</strong> — changes here flow into {kids.length === 1 ? 'it' : 'them'}, except phases {kids.length === 1 ? 'it' : 'they'} changed or removed.</>
                  : 'Issues already in a round keep the phases they started with.')}
              </span>
              <span className="ml-auto flex items-center gap-2">
                {dirty && <Button size="sm" variant="ghost" className="h-8" disabled={busy}
                  onClick={() => (stale ? void reloadSaved() : setDraft(selected.phases.map((p) => ({ ...p }))))}>Discard</Button>}
                <Button size="sm" className="h-8" disabled={!dirty || !!problem || busy || stale}
                  onClick={() => void savePhases()}>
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
                {ordered.map((t) => <option key={t.id} value={t.id}>{trackName(t)}</option>)}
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
