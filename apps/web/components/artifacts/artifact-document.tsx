'use client';

/**
 * Typed artifacts — the body of the document page for non-markdown kinds. Looks up the kind's
 * editor in the registry, keeps an editable draft, saves it as a new revision (same endpoint as
 * markdown documents), and offers version history with Revert, a text diff for source-based kinds
 * and a Before/After compare for mockups.
 *
 * `hideTitle` drops the name / kind / version bar so only the editor shows; Lock, History and Save
 * then render into `actionsSlot` (an element in the caller's header) — or, without one, in a slim
 * bar of their own.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { toast } from 'sonner';
import { History, Loader2, Lock, Unlock, RotateCcw, Save, X, GitCompare } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { IconTooltip } from '@/components/ui/icon-tooltip';
import { cn } from '@/lib/utils';
import { apiFetch } from '@/lib/use-api';
import { lineDiff } from '@/lib/line-diff';
import { getEditor } from '@/lib/editors/registry';
import type { ContentByKind, VisualKind } from '@/lib/editors/types';
import { useThemeMode } from '@/components/editors/use-theme-mode';
import { CompareSlider } from '@/components/editors/mockup/compare-slider';

interface RevisionSummary { id: string; revision_number: number; summary?: string | null; created_at: string }
interface RevisionFull extends RevisionSummary { content_json: unknown }

export function ArtifactDocument({
  owner, repo, docId, kind, title, currentRevision, isLocked, lockedBy, onSaved, hideTitle = false, actionsSlot = null,
}: {
  owner: string;
  repo: string;
  docId: string;
  kind: VisualKind;
  title: string;
  currentRevision: { id: string; revision_number: number; content_json: unknown } | null;
  isLocked: boolean;
  lockedBy?: string | null;
  onSaved: () => void;
  hideTitle?: boolean;
  actionsSlot?: HTMLElement | null;
}) {
  const def = getEditor(kind);
  const theme = useThemeMode();
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const initial = useMemo(
    () => (currentRevision ? def.fromJson(currentRevision.content_json) : def.empty()),
    [currentRevision, def],
  ) as ContentByKind[VisualKind];
  const [draft, setDraft] = useState<ContentByKind[VisualKind]>(initial);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [revisions, setRevisions] = useState<RevisionSummary[] | null>(null);
  const [viewing, setViewing] = useState<RevisionFull | null>(null);
  const [compare, setCompare] = useState(false);
  const [reverting, setReverting] = useState(false);
  const [locking, setLocking] = useState(false);

  useEffect(() => { setDraft(initial); setDirty(false); }, [initial]);

  const onChange = useCallback((next: ContentByKind[VisualKind]) => { setDraft(next); setDirty(true); }, []);

  const save = useCallback(async () => {
    if (!dirty || saving || isLocked) return;
    setSaving(true);
    try {
      await apiFetch(`${base}/revisions`, {
        method: 'POST',
        body: JSON.stringify({ content_json: draft, summary: `Edited ${def.label.toLowerCase()}` }),
      });
      setDirty(false);
      setRevisions(null);
      toast.success('Saved as a new revision');
      onSaved();
    } catch (e: any) {
      toast.error(e?.message || 'Save failed');
    } finally {
      setSaving(false);
    }
  }, [base, def.label, dirty, draft, isLocked, onSaved, saving]);

  // Cmd/Ctrl+S saves; warn before leaving with unsaved changes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') { e.preventDefault(); void save(); }
    };
    const onUnload = (e: BeforeUnloadEvent) => { if (dirty) { e.preventDefault(); e.returnValue = ''; } };
    window.addEventListener('keydown', onKey);
    window.addEventListener('beforeunload', onUnload);
    return () => { window.removeEventListener('keydown', onKey); window.removeEventListener('beforeunload', onUnload); };
  }, [dirty, save]);

  const openHistory = async () => {
    setHistoryOpen(true);
    setViewing(null);
    try {
      const list = await apiFetch<RevisionSummary[]>(`${base}/revisions`);
      setRevisions([...list].sort((a, b) => b.revision_number - a.revision_number));
    } catch (e: any) {
      toast.error(e?.message || 'Could not load history');
      setRevisions([]);
    }
  };

  const view = async (r: RevisionSummary) => {
    try {
      setViewing(await apiFetch<RevisionFull>(`${base}/revisions/${r.id}`));
      setCompare(false);
    } catch (e: any) {
      toast.error(e?.message || 'Could not load revision');
    }
  };

  const revert = async (n: number) => {
    setReverting(true);
    try {
      await apiFetch(`${base}/revert`, { method: 'POST', body: JSON.stringify({ revision_number: n }) });
      toast.success(`Reverted to v${n}`);
      setHistoryOpen(false);
      setRevisions(null);
      onSaved();
    } catch (e: any) {
      toast.error(e?.message || 'Revert failed');
    } finally {
      setReverting(false);
    }
  };

  // Lock / Unlock — same endpoints (and server-side permission checks) as markdown specs.
  const toggleLock = async () => {
    if (locking) return;
    setLocking(true);
    try {
      await apiFetch(`${base}/${isLocked ? 'unlock' : 'lock'}`, { method: 'POST', body: JSON.stringify({ reason: null }) });
      toast.success(isLocked ? 'Unlocked' : `${def.label} locked — read only`);
      onSaved?.();
    } catch (e: any) {
      toast.error(e?.message || (isLocked ? 'Unlock failed' : 'Lock failed'));
    } finally {
      setLocking(false);
    }
  };

  const Editor = def.Editor as React.ComponentType<any>;
  const Viewer = def.Viewer as React.ComponentType<any>;
  const viewingContent = viewing ? def.fromJson(viewing.content_json) : null;
  const viewingText = viewingContent ? def.diffText(viewingContent as any) : null;
  const currentText = def.diffText(draft as any);
  const Icon = def.icon;

  // Compact actions for the caller's header (hideTitle): icon buttons with tooltips + Save.
  const compactActions = (
    <div className="flex shrink-0 items-center gap-1">
      {isLocked && (
        <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] text-amber-700 dark:text-amber-300" title={lockedBy ? `Locked by ${lockedBy} — read only` : 'Locked — read only'}>
          <Lock className="h-3 w-3" /> Locked
        </span>
      )}
      {dirty && <span className="px-1 text-xs text-muted-foreground">Unsaved changes</span>}
      <IconTooltip label={isLocked ? 'Unlock so it can be edited again' : dirty ? 'Save your changes before locking' : 'Lock — make it read-only'}>
        <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={toggleLock} disabled={locking || (!isLocked && dirty)} aria-label={isLocked ? 'Unlock' : 'Lock'}>
          {locking ? <Loader2 className="h-4 w-4 animate-spin" /> : isLocked ? <Unlock className="h-4 w-4" /> : <Lock className="h-4 w-4" />}
        </Button>
      </IconTooltip>
      <IconTooltip label="Version history">
        <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={openHistory} aria-label="Version history">
          <History className="h-4 w-4" />
        </Button>
      </IconTooltip>
      <IconTooltip label={isLocked ? 'Locked — read only' : dirty ? 'Save (⌘/Ctrl+S)' : 'No changes to save'}>
        {/* span: a disabled button gets no hover, so the tooltip hangs off this wrapper */}
        <span className="inline-flex">
          <Button
            variant="ghost"
            size="sm"
            className={cn('h-8 w-8 p-0', dirty && !isLocked && 'text-primary hover:text-primary')}
            onClick={save}
            disabled={!dirty || saving || isLocked}
            aria-label="Save"
          >
            {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          </Button>
        </span>
      </IconTooltip>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 flex-col">
      {hideTitle ? (
        actionsSlot
          ? createPortal(compactActions, actionsSlot)
          : <div className="flex justify-end border-b px-4 py-1.5">{compactActions}</div>
      ) : (
      <div className="flex flex-wrap items-center gap-2 border-b px-4 py-2">
        <Icon className="h-4 w-4 text-muted-foreground" />
        <span className="text-sm font-medium">{title}</span>
        <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-muted-foreground">{def.label}</span>
        {currentRevision && <span className="text-xs text-muted-foreground">v{currentRevision.revision_number}</span>}
        {isLocked && (
          <span className="inline-flex items-center gap-1 rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] text-amber-700 dark:text-amber-300">
            <Lock className="h-3 w-3" /> Locked{lockedBy ? ` by ${lockedBy}` : ''} — read only
          </span>
        )}
        <div className="flex-1" />
        {dirty && <span className="text-xs text-muted-foreground">Unsaved changes</span>}
        <Button variant="ghost" size="sm" className="h-8 gap-1" onClick={toggleLock} disabled={locking || (!isLocked && dirty)}
          title={isLocked ? 'Unlock so it can be edited again' : dirty ? 'Save your changes before locking' : 'Lock — make it read-only'}>
          {locking ? <Loader2 className="h-4 w-4 animate-spin" /> : isLocked ? <Unlock className="h-4 w-4" /> : <Lock className="h-4 w-4" />}
          {isLocked ? 'Unlock' : 'Lock'}
        </Button>
        <Button variant="ghost" size="sm" className="h-8 gap-1" onClick={openHistory}><History className="h-4 w-4" /> History</Button>
        <Button size="sm" className="h-8 gap-1" onClick={save} disabled={!dirty || saving || isLocked} title="Save (⌘/Ctrl+S)">
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />} Save
        </Button>
      </div>
      )}

      <div className="relative flex min-h-0 flex-1">
        <div className="min-h-0 min-w-0 flex-1 overflow-auto p-4">
          <Editor value={draft} onChange={onChange} readOnly={isLocked} theme={theme} />
        </div>

        {historyOpen && (
          <aside className="absolute inset-y-0 right-0 z-20 flex w-[420px] max-w-full flex-col border-l bg-background shadow-2xl">
            <div className="flex items-center gap-2 border-b px-3 py-2">
              <History className="h-4 w-4" />
              <span className="text-sm font-medium">{viewing ? `Revision v${viewing.revision_number}` : 'Version history'}</span>
              <div className="flex-1" />
              {viewing && <Button variant="ghost" size="sm" className="h-7 text-xs" onClick={() => setViewing(null)}>Back</Button>}
              <Button variant="ghost" size="sm" className="h-7 w-7 p-0" onClick={() => setHistoryOpen(false)}><X className="h-4 w-4" /></Button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-3">
              {!viewing && revisions === null && <div className="flex justify-center py-6"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>}
              {!viewing && revisions && (
                <ul className="divide-y rounded-md border">
                  {revisions.map((r, i) => (
                    <li key={r.id}>
                      <button type="button" onClick={() => view(r)} className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-muted/50">
                        <span className="font-mono text-xs text-muted-foreground">v{r.revision_number}</span>
                        <span className="min-w-0 flex-1 truncate">{r.summary || 'Revision'}</span>
                        {i === 0 && <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">current</span>}
                        <span className="text-[11px] text-muted-foreground">{new Date(r.created_at).toLocaleString(undefined, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              {viewing && viewingContent && (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" variant="outline" className="h-7 gap-1 text-xs" disabled={reverting || isLocked} onClick={() => revert(viewing.revision_number)}>
                      {reverting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <RotateCcw className="h-3.5 w-3.5" />} Revert to this
                    </Button>
                    {kind === 'mockup' && (
                      <Button size="sm" variant={compare ? 'secondary' : 'outline'} className="h-7 gap-1 text-xs" onClick={() => setCompare((c) => !c)}>
                        <GitCompare className="h-3.5 w-3.5" /> Before / After
                      </Button>
                    )}
                  </div>
                  <div className="overflow-hidden rounded-md border bg-card">
                    <Viewer value={viewingContent} theme={theme} />
                  </div>
                  {viewingText !== null && currentText !== null && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">Diff vs current</div>
                      <pre className="max-h-80 overflow-auto rounded-md border font-mono text-[11px]">
                        {lineDiff(viewingText, currentText).map((d, i) => (
                          <div key={i} className={d.t === 'add' ? 'bg-emerald-500/15' : d.t === 'del' ? 'bg-red-500/15' : ''}>
                            {d.t === 'add' ? '+ ' : d.t === 'del' ? '- ' : '  '}{d.s}
                          </div>
                        ))}
                      </pre>
                    </div>
                  )}
                </div>
              )}
            </div>
          </aside>
        )}
      </div>

      {compare && viewing && kind === 'mockup' && viewingContent && (
        <div className="fixed inset-0 z-50 flex flex-col bg-background/95 p-4 backdrop-blur">
          <div className="mb-3 flex items-center gap-2">
            <GitCompare className="h-4 w-4" />
            <span className="text-sm font-medium">Before (v{viewing.revision_number}) / After (current)</span>
            <div className="flex-1" />
            <Button variant="ghost" size="sm" onClick={() => setCompare(false)}><X className="mr-1 h-4 w-4" /> Close</Button>
          </div>
          <div className="min-h-0 flex-1 overflow-auto">
            <CompareSlider before={(viewingContent as any).html} after={(draft as any).html}
              beforeLabel={`v${viewing.revision_number}`} afterLabel="Current" height={720} />
          </div>
        </div>
      )}
    </div>
  );
}
