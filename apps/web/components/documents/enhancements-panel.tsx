'use client';

/**
 * Enhancements rail (atlas #110) — propose a change to a document WITHOUT forking a version.
 *
 * The document is the one true master copy. An enhancement is a change request filed beside it, and
 * the API classifies it the moment it's written: does it only ADD sections the master doesn't have, or
 * does it REWRITE something the master already says? That answer is the whole point, so it is the
 * loudest thing in this panel — a live badge while you type ("Preview"), a badge on every row, and a
 * per-section before/after on the detail view.
 *
 * Accepting merges the proposal into the master as ONE new version, tagged with the enhancement's ref;
 * the Master tab then shows the document section by section with the enhancements that authored each.
 *
 * Everything here is driven by /workspaces/{slug}/documents/{docId}/{enhancements,master} — no local
 * merging, so what you see is exactly what the server would do.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { relativeTime as when } from '@/lib/relative-time';
import {
  ArrowLeft, Check, FilePlus2, GitPullRequestArrow, Loader2, Plus, RefreshCw,
  ShieldAlert, Sparkles, Trash2, X,
} from 'lucide-react';

type ImpactStatus = 'added' | 'modified' | 'removed' | 'unchanged';

interface ImpactSection {
  key: string;
  heading: string;
  level: number;
  status: ImpactStatus;
  master_excerpt?: string | null;
  proposed_excerpt?: string | null;
}

interface Enhancement {
  id: string;
  number: number;
  ref: string;
  title: string;
  body?: string | null;
  proposed_text: string;
  target_section_key?: string | null;
  removed_sections: string[];
  status: 'open' | 'accepted' | 'rejected' | 'withdrawn';
  kind?: 'additive' | 'modifying' | 'no_change' | null;
  impact: ImpactSection[];
  modified_keys: string[];
  added_keys: string[];
  touches_existing: boolean;
  drifted_keys: string[];
  is_stale: boolean;
  base_revision_number?: number | null;
  applied_revision_number?: number | null;
  author_username?: string | null;
  decided_by_username?: string | null;
  decision_note?: string | null;
  created_at?: string | null;
}

interface ImpactPreview {
  kind: 'additive' | 'modifying' | 'no_change';
  sections: ImpactSection[];
  modified_keys: string[];
  added_keys: string[];
  touches_existing: boolean;
}

interface MasterLink { id?: string; ref: string; title: string; applied_revision_number?: number | null }
interface MasterSection {
  key: string; heading: string; level: number; body: string; enhancements: MasterLink[];
}
interface MasterCopy {
  title: string;
  revision_number?: number | null;
  content_text: string;
  sections: MasterSection[];
  unanchored_enhancements: MasterLink[];
  open_count: number;
  accepted_count: number;
}

const STATUS_STYLE: Record<Enhancement['status'], string> = {
  open: 'bg-primary/10 text-primary',
  accepted: 'bg-success/15 text-success',
  rejected: 'bg-destructive/10 text-destructive',
  withdrawn: 'bg-muted text-muted-foreground',
};

// The impact badge. "Changes existing" is the one a reviewer must not miss, so it gets the warning
// tone; purely additive is calm; a no-op is muted because there is nothing to decide.
function KindBadge({ kind, className }: { kind?: string | null; className?: string }) {
  if (!kind) return null;
  const map: Record<string, [string, string]> = {
    modifying: ['Changes existing', 'bg-warning/15 text-warning'],
    additive: ['Adds new', 'bg-success/15 text-success'],
    no_change: ['No change', 'bg-muted text-muted-foreground'],
  };
  const hit = map[kind];
  if (!hit) return null;
  return (
    <span className={cn('shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold', hit[1], className)}>
      {hit[0]}
    </span>
  );
}

function SectionImpact({ s }: { s: ImpactSection }) {
  const label: Record<ImpactStatus, string> = {
    added: 'New section', modified: 'Rewrites this section',
    removed: 'Removes this section', unchanged: 'Unchanged',
  };
  const tone: Record<ImpactStatus, string> = {
    added: 'text-success', modified: 'text-warning',
    removed: 'text-destructive', unchanged: 'text-muted-foreground',
  };
  return (
    <div className="rounded-md border border-border p-2">
      <div className="flex items-baseline gap-1.5">
        <span className="min-w-0 flex-1 truncate text-[12px] font-semibold">{s.heading || 'Preamble'}</span>
        <span className={cn('shrink-0 text-[10px] font-semibold uppercase', tone[s.status])}>
          {label[s.status]}
        </span>
      </div>
      {s.status === 'modified' && s.master_excerpt && (
        <pre className="mt-1.5 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-destructive/5 p-1.5 text-[11px] leading-[16px] text-muted-foreground">
          {s.master_excerpt}
        </pre>
      )}
      {s.proposed_excerpt && (
        <pre className={cn(
          'mt-1.5 max-h-24 overflow-auto whitespace-pre-wrap rounded p-1.5 text-[11px] leading-[16px]',
          s.status === 'unchanged' ? 'bg-muted/50 text-muted-foreground' : 'bg-success/5',
        )}>
          {s.proposed_excerpt}
        </pre>
      )}
    </div>
  );
}

export function EnhancementsPanel({
  slug, docId, canDecide = true, meUsername, onMasterChanged,
}: {
  slug: string;
  docId: string;
  /** Whether this viewer may accept/reject. The API is the real gate; this only hides dead buttons. */
  canDecide?: boolean;
  /** The viewer's username — only its author may withdraw or edit a proposal. */
  meUsername?: string | null;
  /** Called after the master copy moves, so the document body can refetch. */
  onMasterChanged?: () => void;
}) {
  const base = `/workspaces/${slug}/documents/${docId}`;
  const [view, setView] = useState<'list' | 'new' | 'detail' | 'master'>('list');
  const [rows, setRows] = useState<Enhancement[]>([]);
  const [master, setMaster] = useState<MasterCopy | null>(null);
  const [selected, setSelected] = useState<Enhancement | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, m] = await Promise.all([
        apiFetch<Enhancement[]>(`${base}/enhancements`),
        apiFetch<MasterCopy>(`${base}/master`),
      ]);
      setRows(list);
      setMaster(m);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load enhancements.');
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => { load(); }, [load]);

  const openCount = rows.filter((r) => r.status === 'open').length;

  if (loading) {
    return <div className="flex justify-center py-8"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>;
  }
  if (error) {
    return (
      <div className="space-y-2 px-1 py-6 text-center">
        <p className="text-[12px] text-destructive">{error}</p>
        <Button size="sm" variant="outline" className="h-7 gap-1.5" onClick={load}>
          <RefreshCw className="h-3 w-3" /> Retry
        </Button>
      </div>
    );
  }

  if (view === 'new') {
    return (
      <NewEnhancementForm
        base={base}
        sections={master?.sections ?? []}
        onCancel={() => setView('list')}
        onCreated={async () => { setView('list'); await load(); }}
      />
    );
  }

  if (view === 'detail' && selected) {
    return (
      <EnhancementDetail
        base={base}
        enhancement={selected}
        canDecide={canDecide}
        meUsername={meUsername}
        onBack={() => { setSelected(null); setView('list'); }}
        onChanged={async (masterMoved) => {
          await load();
          if (masterMoved) onMasterChanged?.();
          setSelected(null);
          setView('list');
        }}
      />
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-1">
        <button
          type="button" onClick={() => setView('list')}
          className={cn('rounded px-2 py-1 text-[12px] font-medium',
            view === 'list' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground')}
        >
          Enhancements{openCount ? ` (${openCount})` : ''}
        </button>
        <button
          type="button" onClick={() => setView('master')}
          className={cn('rounded px-2 py-1 text-[12px] font-medium',
            view === 'master' ? 'bg-accent text-foreground' : 'text-muted-foreground hover:text-foreground')}
        >
          Master copy
        </button>
        {view === 'list' && (
          <Button size="sm" className="ml-auto h-7 gap-1 px-2" onClick={() => setView('new')}>
            <Plus className="h-3 w-3" /> New
          </Button>
        )}
      </div>

      {view === 'master' ? (
        <MasterCopyView master={master} />
      ) : rows.length === 0 ? (
        <div className="rounded-md border border-dashed border-border px-3 py-8 text-center">
          <GitPullRequestArrow className="mx-auto mb-2 h-5 w-5 text-muted-foreground/60" />
          <p className="text-[12px] text-muted-foreground">
            No enhancements yet. File one to propose a change without forking a new version of the document.
          </p>
        </div>
      ) : (
        <ul className="space-y-1.5">
          {rows.map((e) => (
            <li key={e.id}>
              <button
                type="button"
                onClick={() => { setSelected(e); setView('detail'); }}
                className="w-full rounded-md border border-border p-2 text-left hover:bg-accent/50"
              >
                <div className="flex items-baseline gap-1.5">
                  <span className="shrink-0 font-mono text-[11px] font-bold text-muted-foreground">{e.ref}</span>
                  <span className="min-w-0 flex-1 truncate text-[12.5px] font-medium">{e.title}</span>
                  <span className={cn('shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase',
                    STATUS_STYLE[e.status])}>
                    {e.status}
                  </span>
                </div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                  <KindBadge kind={e.kind} />
                  {e.is_stale && (
                    <span className="inline-flex items-center gap-1 rounded bg-destructive/10 px-1.5 py-0.5 text-[10px] font-semibold text-destructive">
                      <ShieldAlert className="h-2.5 w-2.5" /> Master moved on
                    </span>
                  )}
                  {e.applied_revision_number != null && (
                    <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                      merged into v{e.applied_revision_number}
                    </span>
                  )}
                  <span className="text-[11px] text-muted-foreground">
                    {e.author_username || 'someone'}
                    {e.created_at ? ` · ${when(e.created_at).rel}` : ''}
                  </span>
                </div>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ── the master copy, with its links ─────────────────────────────────────────

function MasterCopyView({ master }: { master: MasterCopy | null }) {
  if (!master) return null;
  return (
    <div className="space-y-2">
      <p className="text-[11.5px] leading-[17px] text-muted-foreground">
        One master copy{master.revision_number != null ? ` — v${master.revision_number}` : ''}.{' '}
        {master.accepted_count} enhancement{master.accepted_count === 1 ? '' : 's'} merged in,{' '}
        {master.open_count} still open.
      </p>
      {master.sections.length === 0 ? (
        <p className="px-1 py-4 text-center text-[12px] text-muted-foreground">This document has no content yet.</p>
      ) : (
        <ul className="space-y-1">
          {master.sections.map((s) => (
            <li key={s.key} className="rounded-md border border-border p-2"
                style={{ marginLeft: Math.max(0, (s.level - 1)) * 8 }}>
              <div className="truncate text-[12px] font-semibold">{s.heading || 'Preamble'}</div>
              {s.enhancements.length > 0 ? (
                <div className="mt-1 flex flex-wrap gap-1">
                  {s.enhancements.map((x) => (
                    <span key={x.ref}
                          title={`${x.title}${x.applied_revision_number != null ? ` — merged into v${x.applied_revision_number}` : ''}`}
                          className="inline-flex items-center gap-1 rounded bg-primary/10 px-1.5 py-0.5 text-[10px] font-medium text-primary">
                      <Sparkles className="h-2.5 w-2.5" /> {x.ref}
                    </span>
                  ))}
                </div>
              ) : (
                <div className="mt-1 text-[10.5px] text-muted-foreground">Original text</div>
              )}
            </li>
          ))}
        </ul>
      )}
      {master.unanchored_enhancements.length > 0 && (
        <div className="rounded-md border border-warning/40 bg-warning/5 p-2">
          <div className="text-[11px] font-semibold text-warning">Merged, but their sections are gone</div>
          <p className="mt-1 text-[11px] text-muted-foreground">
            {master.unanchored_enhancements.map((x) => x.ref).join(', ')} — a later change renamed or
            removed the sections they wrote.
          </p>
        </div>
      )}
    </div>
  );
}

// ── filing a new enhancement ────────────────────────────────────────────────

function NewEnhancementForm({
  base, sections, onCancel, onCreated,
}: {
  base: string;
  sections: MasterSection[];
  onCancel: () => void;
  onCreated: () => void | Promise<void>;
}) {
  const [title, setTitle] = useState('');
  const [proposed, setProposed] = useState('');
  const [rationale, setRationale] = useState('');
  const [target, setTarget] = useState('');
  const [preview, setPreview] = useState<ImpactPreview | null>(null);
  const [saving, setSaving] = useState(false);

  const payload = useMemo(() => ({
    title: title.trim() || 'Enhancement',
    proposed_text: proposed,
    body: rationale || null,
    target_section: target || null,
    removed_sections: [] as string[],
  }), [title, proposed, rationale, target]);

  // Live classification while you type — the same endpoint the create call uses, so the badge can
  // never disagree with what filing it would actually do.
  useEffect(() => {
    if (!proposed.trim()) { setPreview(null); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      apiFetch<ImpactPreview>(`${base}/enhancements/preview`, {
        method: 'POST', body: JSON.stringify(payload),
      })
        .then((p) => { if (!cancelled) setPreview(p); })
        .catch(() => { if (!cancelled) setPreview(null); });
    }, 400);
    return () => { cancelled = true; clearTimeout(t); };
  }, [base, payload, proposed]);

  const submit = async () => {
    if (!title.trim()) { toast.error('Give the enhancement a title.'); return; }
    if (!proposed.trim()) { toast.error('Describe what the document should say.'); return; }
    setSaving(true);
    try {
      await apiFetch(`${base}/enhancements`, { method: 'POST', body: JSON.stringify(payload) });
      toast.success('Enhancement filed — the master copy is unchanged until it is accepted.');
      await onCreated();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not file the enhancement.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-3">
      <button type="button" onClick={onCancel}
              className="flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Enhancements
      </button>

      <div className="space-y-1">
        <label className="text-[11px] font-semibold text-muted-foreground">Title</label>
        <input
          value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Support wallet payments"
          className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-[12.5px] outline-none focus:border-primary"
        />
      </div>

      <div className="space-y-1">
        <label className="text-[11px] font-semibold text-muted-foreground">Section to change</label>
        <select
          value={target} onChange={(e) => setTarget(e.target.value)}
          className="w-full rounded-md border border-border bg-background px-2 py-1.5 text-[12.5px] outline-none focus:border-primary"
        >
          <option value="">New section (nothing existing)</option>
          {sections.map((s) => (
            <option key={s.key} value={s.key}>{s.heading || 'Preamble'}</option>
          ))}
        </select>
      </div>

      <div className="space-y-1">
        <label className="text-[11px] font-semibold text-muted-foreground">
          {target ? 'What that section should say' : 'What to add'}
        </label>
        <textarea
          value={proposed} onChange={(e) => setProposed(e.target.value)} rows={7}
          placeholder={target ? 'The replacement text for that section…' : 'Markdown. Use ## headings for multiple sections.'}
          className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 font-mono text-[11.5px] leading-[17px] outline-none focus:border-primary"
        />
      </div>

      <div className="space-y-1">
        <label className="text-[11px] font-semibold text-muted-foreground">Why (optional)</label>
        <textarea
          value={rationale} onChange={(e) => setRationale(e.target.value)} rows={2}
          placeholder="Rationale for the change — kept with the enhancement, never merged into the document."
          className="w-full resize-y rounded-md border border-border bg-background px-2 py-1.5 text-[12px] outline-none focus:border-primary"
        />
      </div>

      {preview && (
        <div className="space-y-1.5 rounded-md border border-border bg-muted/30 p-2">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] font-semibold text-muted-foreground">Impact</span>
            <KindBadge kind={preview.kind} />
          </div>
          {preview.touches_existing && (
            <p className="text-[11px] leading-[16px] text-warning">
              This rewrites text the document already has. Accepting replaces it in the master copy.
            </p>
          )}
          {preview.sections.map((s) => <SectionImpact key={s.key} s={s} />)}
        </div>
      )}

      <div className="flex gap-2">
        <Button size="sm" className="h-7 flex-1 gap-1.5" onClick={submit} disabled={saving}>
          {saving ? <Loader2 className="h-3 w-3 animate-spin" /> : <FilePlus2 className="h-3 w-3" />} File it
        </Button>
        <Button size="sm" variant="outline" className="h-7" onClick={onCancel} disabled={saving}>Cancel</Button>
      </div>
    </div>
  );
}

// ── one enhancement ─────────────────────────────────────────────────────────

function EnhancementDetail({
  base, enhancement, canDecide, meUsername, onBack, onChanged,
}: {
  base: string;
  enhancement: Enhancement;
  canDecide: boolean;
  meUsername?: string | null;
  onBack: () => void;
  /** ``masterMoved`` is true only when the document body actually changed (an accept). */
  onChanged: (masterMoved: boolean) => void | Promise<void>;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const e = enhancement;
  const url = `${base}/enhancements/${e.id}`;
  // Only the author may withdraw. And nobody self-merges a rewrite of existing text unless they own
  // the document — which the client can't know, so this warns rather than disables and lets the API
  // (the real gate) decide.
  const mine = !!meUsername && e.author_username === meUsername;
  const selfMergeRisk = mine && e.kind === 'modifying';

  const act = async (action: 'accept' | 'reject' | 'withdraw', body: object = {}) => {
    setBusy(action);
    try {
      await apiFetch(`${url}/${action}`, { method: 'POST', body: JSON.stringify(body) });
      toast.success(action === 'accept'
        ? `${e.ref} merged into the master copy as a new version.`
        : `${e.ref} ${action === 'reject' ? 'rejected' : 'withdrawn'} — the master copy is unchanged.`);
      await onChanged(action === 'accept');
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'That did not work.';
      // 409 on a drifted proposal is the one error worth offering a way past, and only explicitly.
      if (action === 'accept' && /changed under this enhancement/i.test(msg)) {
        toast.error(msg, {
          action: { label: 'Accept anyway', onClick: () => act('accept', { force: true }) },
          duration: 12000,
        });
      } else {
        toast.error(msg);
      }
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <button type="button" onClick={onBack}
              className="flex items-center gap-1 text-[12px] text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-3.5 w-3.5" /> Enhancements
      </button>

      <div>
        <div className="flex items-baseline gap-1.5">
          <span className="shrink-0 font-mono text-[11px] font-bold text-muted-foreground">{e.ref}</span>
          <span className="min-w-0 flex-1 text-[13px] font-semibold">{e.title}</span>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <span className={cn('rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase', STATUS_STYLE[e.status])}>
            {e.status}
          </span>
          <KindBadge kind={e.kind} />
          <span className="text-[11px] text-muted-foreground">
            {e.author_username || 'someone'}
            {e.base_revision_number != null ? ` · against v${e.base_revision_number}` : ''}
          </span>
        </div>
      </div>

      {e.body && (
        <p className="whitespace-pre-wrap rounded-md bg-muted/40 p-2 text-[12px] leading-[18px]">{e.body}</p>
      )}

      {e.is_stale && (
        <div className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-[11.5px] leading-[17px] text-destructive">
          The master copy changed under this proposal ({e.drifted_keys.join(', ')}) since it was written.
          Re-read it before accepting.
        </div>
      )}

      <div className="space-y-1.5">
        <div className="text-[11px] font-semibold text-muted-foreground">
          {e.status === 'open' ? 'What this would change' : 'What this changed'}
        </div>
        {e.impact.length === 0
          ? <p className="text-[11.5px] text-muted-foreground">Nothing to apply.</p>
          : e.impact.map((s) => <SectionImpact key={`${s.key}-${s.status}`} s={s} />)}
      </div>

      {e.status !== 'open' && (
        <p className="text-[11.5px] text-muted-foreground">
          {e.status === 'accepted' && e.applied_revision_number != null
            ? `Merged into the master copy as v${e.applied_revision_number}`
            : `${e.status[0].toUpperCase()}${e.status.slice(1)}`}
          {e.decided_by_username ? ` by ${e.decided_by_username}` : ''}.
          {e.decision_note ? ` "${e.decision_note}"` : ''}
        </p>
      )}

      {e.status === 'open' && (
        <div className="flex flex-wrap gap-2">
          {canDecide && (
            <>
              <Button size="sm" className="h-7 gap-1.5" disabled={!!busy || e.kind === 'no_change'}
                      onClick={() => act('accept')}>
                {busy === 'accept' ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}
                Accept into master
              </Button>
              <Button size="sm" variant="outline" className="h-7 gap-1.5" disabled={!!busy}
                      onClick={() => act('reject')}>
                {busy === 'reject' ? <Loader2 className="h-3 w-3 animate-spin" /> : <X className="h-3 w-3" />}
                Reject
              </Button>
            </>
          )}
          {mine && (
            <Button size="sm" variant="ghost" className="h-7 gap-1.5 text-muted-foreground" disabled={!!busy}
                    onClick={() => act('withdraw')}>
              {busy === 'withdraw' ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
              Withdraw
            </Button>
          )}
        </div>
      )}
      {e.status === 'open' && e.kind === 'no_change' && (
        <p className="text-[11px] text-muted-foreground">
          This proposes exactly what the master already says — there is nothing to merge.
        </p>
      )}
      {e.status === 'open' && selfMergeRisk && (
        <p className="text-[11px] leading-[16px] text-muted-foreground">
          You filed this and it rewrites existing sections — unless you own the document, someone
          else with edit access has to accept it.
        </p>
      )}
    </div>
  );
}
