'use client';

/**
 * AskDialog — the "Ask" CTA on a chat conversation. Pick workspace people and/or teams, leave a
 * note, and each recipient gets an inbox notification (+ best-effort Slack DM) via the shared
 * mention pipeline: POST /chat-sessions/{id}/ask files ``chat_ask`` mentions that deep-link back
 * here. The note is also posted as a turn so it lands in the transcript. People and teams are the
 * workspace's own directory (/members, /teams) — agents are omitted (they don't read an inbox).
 */

import { useEffect, useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { toast } from 'sonner';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import { ScrollArea } from '@/components/ui/scroll-area';
import { Loader2, Users, AtSign } from 'lucide-react';

type Member = { username: string; email?: string | null; user_type?: string | null; role?: string };
type Team = { id: string; name: string; member_count?: number };

export function AskDialog({
  workspaceSlug, sessionId, sessionTitle, onClose, onAsked, initialNote,
}: {
  workspaceSlug: string;
  sessionId: string;
  sessionTitle?: string | null;
  onClose: () => void;
  onAsked?: () => void;
  // Pre-fill the note — e.g. the "Ask" CTA on a double-clicked response line seeds the quoted line
  // as context so the recipient sees what's being asked about. Absent = empty (the per-message CTA).
  initialNote?: string;
}) {
  const [members, setMembers] = useState<Member[]>([]);
  const [teams, setTeams] = useState<Team[]>([]);
  const [loading, setLoading] = useState(true);
  const [query, setQuery] = useState('');
  const [note, setNote] = useState(initialNote ?? '');
  const [people, setPeople] = useState<Set<string>>(new Set());   // usernames
  const [teamIds, setTeamIds] = useState<Set<string>>(new Set());
  const [sending, setSending] = useState(false);

  useEffect(() => {
    if (!workspaceSlug) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([
      apiFetch<Member[]>(`/workspaces/${workspaceSlug}/members`).catch(() => [] as Member[]),
      apiFetch<Team[]>(`/workspaces/${workspaceSlug}/teams`).catch(() => [] as Team[]),
    ]).then(([m, t]) => {
      if (cancelled) return;
      setMembers((Array.isArray(m) ? m : []).filter((x) => x.user_type !== 'agent'));
      setTeams(Array.isArray(t) ? t : []);
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [workspaceSlug]);

  const q = query.trim().toLowerCase();
  const shownMembers = useMemo(
    () => (!q ? members : members.filter((m) =>
      m.username.toLowerCase().includes(q) || (m.email || '').toLowerCase().includes(q))),
    [members, q],
  );
  const shownTeams = useMemo(
    () => (!q ? teams : teams.filter((t) => t.name.toLowerCase().includes(q))),
    [teams, q],
  );

  const toggle = (set: Set<string>, key: string, setter: (s: Set<string>) => void) => {
    const next = new Set(set);
    next.has(key) ? next.delete(key) : next.add(key);
    setter(next);
  };

  const recipientCount = people.size + teamIds.size;
  const canSend = !sending && note.trim().length > 0 && recipientCount > 0;

  const submit = async () => {
    if (!canSend) return;
    setSending(true);
    try {
      const res = await apiFetch<{ notified: number }>(`/chat-sessions/${sessionId}/ask`, {
        method: 'POST',
        body: JSON.stringify({
          text: note.trim(),
          usernames: [...people],
          team_ids: [...teamIds],
        }),
      });
      const n = res?.notified ?? 0;
      toast.success(n > 0 ? `Asked — notified ${n} ${n === 1 ? 'person' : 'people'}` : 'Ask sent');
      onAsked?.();
      onClose();
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not send the ask');
    } finally {
      setSending(false);
    }
  };

  return (
    <Dialog open onOpenChange={(o) => { if (!o && !sending) onClose(); }}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <AtSign className="h-4 w-4" /> Ask about this chat
          </DialogTitle>
          <DialogDescription>
            {sessionTitle ? <>“{sessionTitle}” — </> : null}
            they’ll get an inbox notification linking back to this conversation.
          </DialogDescription>
        </DialogHeader>

        <Textarea
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="What do you want to ask? (e.g. can you review this before I turn it into a spec?)"
          className="min-h-[80px]"
        />

        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search people & teams…"
          className="h-8"
        />

        <ScrollArea className="h-56 rounded-md border">
          <div className="p-1">
            {loading ? (
              <div className="flex justify-center py-8"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
            ) : (shownMembers.length === 0 && shownTeams.length === 0) ? (
              <p className="px-2 py-6 text-center text-xs text-muted-foreground">No people or teams match.</p>
            ) : (
              <>
                {shownTeams.length > 0 && (
                  <>
                    <div className="px-2 pb-0.5 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">Teams</div>
                    {shownTeams.map((t) => (
                      <label key={t.id} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-accent">
                        <Checkbox checked={teamIds.has(t.id)} onCheckedChange={() => toggle(teamIds, t.id, setTeamIds)} />
                        <Users className="h-3.5 w-3.5 text-muted-foreground" />
                        <span className="truncate">{t.name}</span>
                        {typeof t.member_count === 'number' && (
                          <span className="ml-auto shrink-0 text-[10px] text-muted-foreground">{t.member_count}</span>
                        )}
                      </label>
                    ))}
                  </>
                )}
                {shownMembers.length > 0 && (
                  <>
                    <div className="px-2 pb-0.5 pt-1.5 text-[10px] font-semibold uppercase tracking-wide text-muted-foreground">People</div>
                    {shownMembers.map((m) => (
                      <label key={m.username} className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 text-sm hover:bg-accent">
                        <Checkbox checked={people.has(m.username)} onCheckedChange={() => toggle(people, m.username, setPeople)} />
                        <span className="truncate">@{m.username}</span>
                        {m.email && <span className="ml-auto shrink-0 truncate text-[10px] text-muted-foreground">{m.email}</span>}
                      </label>
                    ))}
                  </>
                )}
              </>
            )}
          </div>
        </ScrollArea>

        <DialogFooter className="items-center gap-2 sm:justify-between">
          <span className="text-xs text-muted-foreground">
            {recipientCount > 0 ? `${recipientCount} selected` : 'Pick people or teams'}
          </span>
          <div className="flex gap-2">
            <Button variant="ghost" onClick={onClose} disabled={sending}>Cancel</Button>
            <Button onClick={submit} disabled={!canSend} className="gap-1.5">
              {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <AtSign className="h-4 w-4" />} Ask
            </Button>
          </div>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
