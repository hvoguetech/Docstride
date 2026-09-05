'use client';

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { MemberCombobox } from './member-combobox';
import {
  Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { RequestReviewDialog } from '@/components/documents/request-review-dialog';
import { Loader2, X, Globe, Users2, UserCheck } from 'lucide-react';

// Per-doc / per-folder sharing in the Documents hub (atlas #437) — the workspace mirror of the
// repo share dialogs (#259/#402). Grant a person, team, or everyone-in-the-workspace viewer/editor
// access to a single doc or folder. Team/public grants are FGA-only. Controlled by `target`.

type Share = { id: string; user_id: string; username: string | null; role: string; kind?: 'user' | 'public' | 'team' };
type Team = { id: string; name: string };
export type ShareTarget = { kind: 'document' | 'folder'; id: string; title: string };

export function WorkspaceShareDialog(
  { slug, target, onClose }: { slug: string; target: ShareTarget | null; onClose: () => void },
) {
  const [shares, setShares] = useState<Share[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [username, setUsername] = useState('');
  const [role, setRole] = useState('viewer');
  const [teamId, setTeamId] = useState('');
  const [teamRole, setTeamRole] = useState('viewer');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reviewOpen, setReviewOpen] = useState(false);

  const base = target
    ? `/workspaces/${slug}/${target.kind === 'folder' ? 'folders' : 'documents'}/${target.id}/shares`
    : '';

  const refresh = useCallback(async () => {
    if (!base) return;
    try { setShares(await apiFetch<Share[]>(base)); }
    catch (e: any) { setError(e?.message || 'Could not load sharing'); }
  }, [base]);
  const loadTeams = useCallback(async () => {
    try { setTeams(await apiFetch<Team[]>(`/workspaces/${slug}/teams`)); } catch { setTeams([]); }
  }, [slug]);

  useEffect(() => {
    if (target) { setError(null); setUsername(''); setTeamId(''); refresh(); loadTeams(); }
  }, [target, refresh, loadTeams]);

  const post = async (body: unknown, onOk?: () => void) => {
    if (busy || !base) return;
    setBusy(true); setError(null);
    try { await apiFetch(base, { method: 'POST', body: JSON.stringify(body) }); onOk?.(); await refresh(); }
    catch (e: any) { setError(e?.message || 'Failed to share'); }
    finally { setBusy(false); }
  };
  const addUser = () => { const u = username.trim(); if (u) post({ username: u, role }, () => setUsername('')); };
  const addTeam = () => { if (teamId) post({ team_id: teamId, role: teamRole }, () => setTeamId('')); };
  const makePublic = () => post({ public: true, role: 'viewer' });
  const sharedPublic = shares.some((s) => s.kind === 'public');

  const revoke = async (granteeId: string) => {
    if (!base) return;
    setBusy(true); setError(null);
    try { await apiFetch(`${base}/${encodeURIComponent(granteeId)}`, { method: 'DELETE' }); await refresh(); }
    catch (e: any) { setError(e?.message || 'Failed to revoke'); }
    finally { setBusy(false); }
  };
  const changeRole = (uname: string, newRole: string) => post({ username: uname, role: newRole });

  const kindLabel = target?.kind === 'folder' ? 'folder' : 'document';

  return (
    <>
    <Dialog open={!!target} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Share {kindLabel}</DialogTitle>
          <DialogDescription>
            {target?.title ? <><span className="font-medium">{target.title}</span> — </> : null}
            <b>Viewer</b> = read-only; <b>editor</b> = edit + submit-for-review.
            {target?.kind === 'folder' ? ' A folder share cascades to the docs inside it.' : ''}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-3 py-1">
          {/* Person */}
          <div className="flex items-end gap-2">
            <div className="flex-1 space-y-1">
              <Label htmlFor="ws-share-username">Person</Label>
              <MemberCombobox
                id="ws-share-username"
                slug={slug}
                value={username}
                onChange={setUsername}
                onEnter={() => { if (!busy) addUser(); }}
              />
            </div>
            <select value={role} onChange={(e) => setRole(e.target.value)} className="h-9 rounded-md border bg-background px-2 text-sm" aria-label="Access role">
              <option value="viewer">Viewer</option>
              <option value="editor">Editor</option>
            </select>
            <Button onClick={addUser} disabled={busy || !username.trim()}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Add'}
            </Button>
          </div>

          {/* Team — or a hint to create one when the workspace has none yet (atlas #437). */}
          {teams.length > 0 ? (
            <div className="flex items-end gap-2">
              <div className="flex-1 space-y-1">
                <Label htmlFor="ws-share-team">Team</Label>
                <select id="ws-share-team" value={teamId} onChange={(e) => setTeamId(e.target.value)} className="h-9 w-full rounded-md border bg-background px-2 text-sm">
                  <option value="">Select a team…</option>
                  {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
                </select>
              </div>
              <select value={teamRole} onChange={(e) => setTeamRole(e.target.value)} className="h-9 rounded-md border bg-background px-2 text-sm" aria-label="Team access role">
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <Button onClick={addTeam} disabled={busy || !teamId} title="Share with team">
                <Users2 className="h-4 w-4" />
              </Button>
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              <Users2 className="mr-1 inline h-3.5 w-3.5" />
              Want to share with a group?{' '}
              <a href={`/workspaces/${slug}/team`} className="underline hover:text-foreground">Create a team</a>
              {' '}in this workspace, then it’ll appear here.
            </p>
          )}

          {/* Public */}
          {!sharedPublic && (
            <Button variant="outline" size="sm" className="w-full" onClick={makePublic} disabled={busy}>
              <Globe className="h-4 w-4 mr-1.5" /> Share with anyone in the workspace (viewer)
            </Button>
          )}

          {error && <p className="text-sm text-destructive">{error}</p>}

          {/* Current grants */}
          <div className="space-y-1">
            <Label className="text-xs text-muted-foreground">People &amp; teams with access</Label>
            {shares.length === 0 ? (
              <p className="text-sm text-muted-foreground">Not shared with anyone yet.</p>
            ) : (
              shares.map((s) => {
                const isUser = s.kind === 'user' || s.kind === undefined;
                return (
                  <div key={s.id} className="flex items-center gap-2 rounded border px-2 py-1.5 text-sm">
                    {s.kind === 'public' ? <Globe className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                      : s.kind === 'team' ? <Users2 className="h-3.5 w-3.5 shrink-0 text-muted-foreground" /> : null}
                    <span className="min-w-0 flex-1 truncate">{s.username}</span>
                    {isUser ? (
                      <select
                        value={s.role}
                        onChange={(e) => changeRole(s.username!, e.target.value)}
                        disabled={busy}
                        className="h-7 rounded-md border bg-background px-1.5 text-xs disabled:opacity-50"
                        aria-label={`Access role for ${s.username}`}
                      >
                        <option value="viewer">Viewer</option>
                        <option value="editor">Editor</option>
                      </select>
                    ) : (
                      <span className="rounded bg-muted px-1.5 py-0.5 text-xs capitalize">{s.role}</span>
                    )}
                    <button type="button" onClick={() => revoke(s.user_id)} disabled={busy} className="text-muted-foreground hover:text-red-600 disabled:opacity-50" title="Revoke access">
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>

          {/* Request review — documents only. Kicks off the review from within the share flow. */}
          {target?.kind === 'document' && (
            <div className="flex items-center justify-between gap-2 border-t pt-3">
              <div className="min-w-0">
                <Label className="text-xs text-muted-foreground">Review</Label>
                <p className="text-xs text-muted-foreground">Ask people to review — or request with no one and you’re the only approver.</p>
              </div>
              <Button variant="outline" size="sm" className="shrink-0 gap-1.5" onClick={() => setReviewOpen(true)}>
                <UserCheck className="h-4 w-4" /> Request review
              </Button>
            </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
    {target?.kind === 'document' && (
      <RequestReviewDialog
        slug={slug}
        docId={target.id}
        open={reviewOpen}
        onClose={() => setReviewOpen(false)}
        preselect={shares.filter((s) => (s.kind === 'user' || s.kind === undefined) && s.username).map((s) => s.username!)}
      />
    )}
    </>
  );
}
