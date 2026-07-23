'use client';

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Loader2, RotateCcw, Save, ChevronRight, ChevronDown, Sparkles } from 'lucide-react';
import { toast } from 'sonner';
import { formatDateTime } from '@/lib/format-date';

// Settings-style page: view + override the LLM prompts behind the spec quality checks for THIS
// project. Overrides resolve repository → workspace → platform → code default; each save is a new
// version (history = audit trail); revert removes this project's override. Publishing is
// project-owner + human only (the API enforces it; non-owners get a 403 surfaced as a toast).

type KeyMeta = { key: string; label: string; description: string };
type PromptVersion = {
  id: string; version: number; system_text: string; user_preamble?: string | null;
  note?: string | null; created_at: string; scope_type: string;
};
type EffectivePrompt = {
  key: string; system_text: string; user_preamble: string; version: number; scope: string;
  override: PromptVersion | null; history: PromptVersion[];
};

// One row in the version-history list: expand to read that version's exact text, or restore it
// (restore re-publishes it as a new active version — append-only, so it's itself reversible).
function HistoryEntry({ h, onRestore, busy }: {
  h: PromptVersion; onRestore: (h: PromptVersion) => void; busy: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  return (
    <div className="rounded border bg-muted/20 p-2 text-xs">
      <div className="flex items-center gap-2 text-muted-foreground">
        <button className="flex items-center gap-1 hover:text-foreground" onClick={() => setExpanded((v) => !v)}>
          {expanded ? <ChevronDown className="h-3 w-3" /> : <ChevronRight className="h-3 w-3" />}
          <span className="font-medium text-foreground">v{h.version}</span>
        </button>
        <span>· {formatDateTime(h.created_at)}</span>
        {h.note && <span className="italic truncate">— {h.note}</span>}
        <Button variant="ghost" size="sm" className="ml-auto h-6 px-2 shrink-0" disabled={busy}
                onClick={() => onRestore(h)} title={`Re-publish v${h.version} as a new active version`}>
          <RotateCcw className="h-3 w-3 mr-1" /> Restore
        </Button>
      </div>
      {expanded && (
        <div className="mt-2 space-y-2">
          <pre className="whitespace-pre-wrap font-mono text-[11px] bg-background rounded p-2 border">{h.system_text}</pre>
          {h.user_preamble ? (
            <div>
              <div className="text-[10px] uppercase tracking-wide text-muted-foreground mb-1">User preamble</div>
              <pre className="whitespace-pre-wrap font-mono text-[11px] bg-background rounded p-2 border">{h.user_preamble}</pre>
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

function PromptCard({ owner, repo, meta }: { owner: string; repo: string; meta: KeyMeta }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [system, setSystem] = useState<string | null>(null);   // null = untouched (show server value)
  const [preamble, setPreamble] = useState<string | null>(null);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  const qk = ['prompts', 'effective', owner, repo, meta.key];
  const url = `/repos/${owner}/${repo}/prompts/${encodeURIComponent(meta.key)}`;
  const { data, isLoading } = useApiQuery<EffectivePrompt>(qk, open ? url : null);

  const sys = system !== null ? system : (data?.system_text ?? '');
  const pre = preamble !== null ? preamble : (data?.user_preamble ?? '');
  const dirty = data != null && (sys !== data.system_text || pre !== (data.user_preamble ?? ''));
  const hasOverride = !!data?.override;

  const reset = () => { setSystem(null); setPreamble(null); setNote(''); };

  const save = async () => {
    if (!sys.trim() || busy) return;
    setBusy(true);
    try {
      await apiFetch(url, {
        method: 'PUT',
        body: JSON.stringify({ system_text: sys, user_preamble: pre, note: note.trim() || undefined }),
      });
      reset();
      qc.invalidateQueries({ queryKey: qk });
      toast.success(`Saved override for ${meta.label}`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to save prompt (project owner only)');
    } finally {
      setBusy(false);
    }
  };

  const revert = async () => {
    if (busy) return;
    setBusy(true);
    try {
      await apiFetch(url, { method: 'DELETE' });
      reset();
      qc.invalidateQueries({ queryKey: qk });
      toast.success(`Reverted ${meta.label} to the default`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to revert (project owner only)');
    } finally {
      setBusy(false);
    }
  };

  // Restore a past version by re-publishing its text as a new active version (append-only — the
  // restore is itself just another entry in history, so nothing is lost and it's reversible).
  const restoreVersion = async (h: PromptVersion) => {
    if (busy) return;
    setBusy(true);
    try {
      await apiFetch(url, {
        method: 'PUT',
        body: JSON.stringify({
          system_text: h.system_text,
          user_preamble: h.user_preamble ?? '',
          note: `Restored from v${h.version}`,
        }),
      });
      reset();
      qc.invalidateQueries({ queryKey: qk });
      toast.success(`Restored ${meta.label} to v${h.version} (published as a new version)`);
    } catch (e: any) {
      toast.error(e?.message || 'Failed to restore (project owner only)');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card>
      <CardHeader className="cursor-pointer" onClick={() => setOpen((v) => !v)}>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <CardTitle className="text-base flex items-center gap-2">
              {open ? <ChevronDown className="h-4 w-4 shrink-0" /> : <ChevronRight className="h-4 w-4 shrink-0" />}
              {meta.label}
              <code className="text-[11px] font-normal text-muted-foreground">{meta.key}</code>
            </CardTitle>
            <CardDescription className="mt-1">{meta.description}</CardDescription>
          </div>
          {open && data && (
            <Badge variant="outline" className="shrink-0 whitespace-nowrap">
              {data.scope === 'code' ? 'Default' : `${data.scope} · v${data.version}`}
            </Badge>
          )}
        </div>
      </CardHeader>

      {open && (
        <CardContent className="space-y-3">
          {isLoading || !data ? (
            <div className="py-6 text-center"><Loader2 className="h-5 w-5 animate-spin mx-auto text-muted-foreground" /></div>
          ) : (
            <>
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">System prompt</label>
                <Textarea value={sys} onChange={(e) => setSystem(e.target.value)} rows={10}
                          className="font-mono text-xs" placeholder="System prompt…" />
              </div>
              <div className="space-y-1">
                <label className="text-xs font-medium text-muted-foreground">User preamble (optional)</label>
                <Textarea value={pre} onChange={(e) => setPreamble(e.target.value)} rows={3}
                          className="font-mono text-xs" placeholder="Prepended to the user message; usually empty." />
              </div>
              <div className="flex items-center gap-2">
                <Input value={note} onChange={(e) => setNote(e.target.value)}
                       placeholder="Change note (optional) — recorded in history" className="text-sm" />
                {hasOverride && (
                  <Button variant="outline" size="sm" onClick={revert} disabled={busy} title="Remove this project's override; fall back to the default">
                    <RotateCcw className="h-3.5 w-3.5 mr-1.5" /> Revert
                  </Button>
                )}
                <Button size="sm" onClick={save} disabled={busy || !dirty || !sys.trim()}>
                  {busy ? <Loader2 className="h-3.5 w-3.5 mr-1.5 animate-spin" /> : <Save className="h-3.5 w-3.5 mr-1.5" />}
                  Save override
                </Button>
              </div>
              {!hasOverride && (
                <p className="text-[11px] text-muted-foreground">
                  No project override — currently using the <strong>{data.scope}</strong> prompt. Saving creates one.
                </p>
              )}

              {data.history.length > 0 && (
                <div className="border-t pt-2">
                  <button className="text-xs text-muted-foreground hover:text-foreground" onClick={() => setShowHistory((v) => !v)}>
                    {showHistory ? 'Hide' : 'Show'} version history ({data.history.length})
                  </button>
                  {showHistory && (
                    <div className="mt-2 space-y-1.5">
                      {data.history.map((h) => (
                        <HistoryEntry key={h.id} h={h} onRestore={restoreVersion} busy={busy} />
                      ))}
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </CardContent>
      )}
    </Card>
  );
}

export default function PromptsPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const { data: keys, isLoading } = useApiQuery<KeyMeta[]>(
    ['prompts', 'list', owner, repo],
    `/repos/${owner}/${repo}/prompts`,
  );

  return (
    <div className="container mx-auto px-4 py-6 space-y-4 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2"><Sparkles className="h-5 w-5" /> Prompts</h1>
        <p className="text-sm text-muted-foreground mt-1">
          Customize the LLM prompts behind this project&apos;s spec quality checks. Overrides are
          versioned and resolve <strong>project → workspace → platform → default</strong>; revert to fall
          back, or view and restore any previous version from its history. Editing is limited to the
          project owner.
        </p>
      </div>

      {isLoading ? (
        <div className="py-12 text-center"><Loader2 className="h-6 w-6 animate-spin mx-auto text-muted-foreground" /></div>
      ) : !keys || keys.length === 0 ? (
        <p className="text-sm text-muted-foreground py-8 text-center">No editable prompts.</p>
      ) : (
        <div className="space-y-3">
          {keys.map((m) => <PromptCard key={m.key} owner={owner} repo={repo} meta={m} />)}
        </div>
      )}
    </div>
  );
}
