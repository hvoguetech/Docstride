'use client';

/**
 * Agent changes (docs/agent-readiness-plan.md, M2) — what agents changed across this workspace's
 * projects, newest first: issue changes (undo any that recorded its before/after value) and document
 * revisions. Pending agent drafts wait here for a person to publish when the workspace makes agent
 * edits land as drafts.
 */

import { useCallback, useEffect, useState } from 'react';
import { useParams } from 'next/navigation';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { formatDateTime } from '@/lib/format-date';
import { Bot, FileText, Loader2, RotateCcw, CircleDot } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { toast } from 'sonner';

interface Change {
  kind: 'issue_change' | 'document_revision' | 'document_draft';
  id: string;
  event_type?: string;
  actor: string | null;
  actor_type: string | null;
  run_id?: string | null;
  owner?: string | null;
  repository: string | null;
  issue_number?: number | null;
  old_value?: string | null;
  new_value?: string | null;
  comment?: string | null;
  document_id?: string;
  title?: string;
  revision_number?: number;
  summary?: string | null;
  at: string | null;
  undoable: boolean;
  undone_at?: string | null;
}

interface Feed { items: Change[]; pending_drafts: Change[]; agent_edits_as_drafts: boolean }

const KINDS: { key: string; label: string }[] = [
  { key: '', label: 'All' },
  { key: 'issue', label: 'Issues' },
  { key: 'document', label: 'Documents' },
];

function humanEvent(t?: string) {
  return (t || 'change').replace(/_/g, ' ');
}

function clip(v?: string | null) {
  if (v == null) return '—';
  return v.length > 80 ? `${v.slice(0, 80)}…` : v;
}

export default function AgentChangesPage() {
  const { slug } = useParams<{ slug: string }>();
  const [kind, setKind] = useState('');
  const [feed, setFeed] = useState<Feed | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const base = `/workspaces/${slug}/agent-changes`;

  const load = useCallback(async () => {
    if (!slug) return;
    setLoading(true);
    try {
      setFeed(await apiFetch<Feed>(`${base}${kind ? `?kind=${kind}` : ''}`));
    } catch { setFeed(null); } finally { setLoading(false); }
  }, [base, slug, kind]);
  useEffect(() => { load(); }, [load]);

  const undo = async (c: Change) => {
    setBusy(c.id);
    try {
      await apiFetch(`${base}/${c.id}/undo`, { method: 'POST' });
      toast.success(`Undid ${humanEvent(c.event_type)} on #${c.issue_number}`);
      await load();
    } catch (e: any) {
      toast.error(e?.message || 'Could not undo');
    } finally { setBusy(null); }
  };

  const togglePolicy = async () => {
    if (!feed) return;
    try {
      const r = await apiFetch<{ agent_edits_as_drafts: boolean }>(`${base}/settings`, {
        method: 'PUT', body: JSON.stringify({ agent_edits_as_drafts: !feed.agent_edits_as_drafts }),
      });
      setFeed({ ...feed, agent_edits_as_drafts: r.agent_edits_as_drafts });
      toast.success(r.agent_edits_as_drafts ? 'Agent edits now land as drafts' : 'Agent edits go live directly');
    } catch (e: any) { toast.error(e?.message || 'Only the workspace owner or an admin can change this'); }
  };

  const issueHref = (c: Change) => {
    if (!c.owner || !c.repository || c.issue_number == null) return null;
    return `/${c.owner}/${c.repository}/issues/${c.issue_number}`;
  };

  return (
    <div className="mx-auto max-w-4xl space-y-5 p-4">
      <div>
        <h1 className="flex items-center gap-2 t-h1"><Bot className="h-6 w-6" /> Agent changes</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Everything agents changed in this workspace&apos;s projects. Undo an issue change, or review the drafts agents left
          for you to publish.
        </p>
      </div>

      {feed && (
        <div className="flex items-center justify-between rounded-lg border p-3 text-sm">
          <div>
            <p className="font-medium">Agent edits land as drafts</p>
            <p className="text-xs text-muted-foreground">
              When on, an agent&apos;s document edit is saved as a draft and only a person can publish it.
            </p>
          </div>
          <Button size="sm" variant={feed.agent_edits_as_drafts ? 'default' : 'outline'} onClick={togglePolicy}>
            {feed.agent_edits_as_drafts ? 'On' : 'Off'}
          </Button>
        </div>
      )}

      {feed && feed.pending_drafts.length > 0 && (
        <div className="space-y-1.5 rounded-lg border border-amber-300 bg-amber-50 p-3 dark:bg-amber-950/30">
          <p className="text-sm font-medium">{feed.pending_drafts.length} draft{feed.pending_drafts.length === 1 ? '' : 's'} waiting for review</p>
          {feed.pending_drafts.map((d) => (
            <div key={d.id} className="flex items-center gap-2 text-xs">
              <FileText className="h-3.5 w-3.5 text-muted-foreground" />
              <Link href={`/workspaces/${slug}/docs/${d.document_id}`} className="font-medium hover:underline">{d.title}</Link>
              <span className="text-muted-foreground">by {d.actor} · {formatDateTime(d.at)}</span>
              {d.summary && <span className="truncate text-muted-foreground">— {d.summary}</span>}
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-1.5">
        {KINDS.map((k) => (
          <button key={k.key || 'all'} type="button" onClick={() => setKind(k.key)}
            className={`rounded-full px-3 py-1 text-xs font-medium ${kind === k.key
              ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:bg-muted/70'}`}>
            {k.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-16 text-sm text-muted-foreground">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading…
        </div>
      ) : !feed || feed.items.length === 0 ? (
        <p className="py-12 text-center text-sm text-muted-foreground">No agent changes yet.</p>
      ) : (
        <div className="space-y-2">
          {feed.items.map((c) => {
            const href = issueHref(c);
            return (
              <div key={`${c.kind}-${c.id}`} className={`rounded-lg border p-3 text-sm ${c.undone_at ? 'opacity-60' : ''}`}>
                <div className="flex flex-wrap items-center gap-2">
                  {c.kind === 'issue_change' ? (
                    <CircleDot className="h-4 w-4 shrink-0 text-muted-foreground" />
                  ) : (
                    <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                  )}
                  <span className="font-medium">{c.actor || 'agent'}</span>
                  {c.actor_type === 'api_key' && (
                    <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">API key</span>
                  )}
                  {c.kind === 'issue_change' ? (
                    <>
                      <span className="text-muted-foreground">{humanEvent(c.event_type)}</span>
                      {href ? (
                        <Link href={href} className="hover:underline">{c.repository} #{c.issue_number}</Link>
                      ) : (
                        <span>{c.repository}</span>
                      )}
                    </>
                  ) : (
                    <>
                      <span className="text-muted-foreground">{c.kind === 'document_draft' ? 'drafted' : 'revised'}</span>
                      <Link href={`/workspaces/${slug}/docs/${c.document_id}`} className="hover:underline">{c.title}</Link>
                      <span className="text-xs text-muted-foreground">v{c.revision_number}</span>
                    </>
                  )}
                  <span className="text-xs text-muted-foreground">{formatDateTime(c.at)}</span>
                  {c.undone_at && <span className="text-xs text-muted-foreground">· undone</span>}
                  {c.undoable && (
                    <Button size="sm" variant="outline" className="ml-auto h-7 gap-1 px-2 text-xs" disabled={busy === c.id}
                      onClick={() => undo(c)}>
                      {busy === c.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <RotateCcw className="h-3 w-3" />} Undo
                    </Button>
                  )}
                </div>
                {c.kind === 'issue_change' && (c.old_value != null || c.new_value != null) && c.event_type !== 'body_changed' && (
                  <p className="mt-1 ml-6 text-xs text-muted-foreground">{clip(c.old_value)} → {clip(c.new_value)}</p>
                )}
                {c.kind !== 'issue_change' && c.summary && (
                  <p className="mt-1 ml-6 text-xs text-muted-foreground">{c.summary}</p>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
