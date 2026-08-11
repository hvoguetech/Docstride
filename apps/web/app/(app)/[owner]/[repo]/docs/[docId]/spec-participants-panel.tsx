'use client';

// Participants panel (atlas #568, participation model P1) — renders who can participate on a spec
// (humans + agents, with role) and the CALLER's own capability set, straight from the unified
// resolver (`GET .../participants`). Controls gate on `me.capabilities` — the same source the API
// and the #555 collab socket read — so the UI never offers an action the server will reject.

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Badge } from '@/components/ui/badge';
import { Users, User as UserIcon, Bot, Loader2 } from 'lucide-react';
import { ShareDialog } from './share-dialog';

interface Participant { user_id: string; username: string; type: string; role: string | null; source: string }
interface Me { user_id: string; username: string; type: string; role: string | null; capabilities: string[] }
interface Resp { me: Me; participants: Participant[] }

// The subset of capabilities worth surfacing to the user, in a sensible reading order.
const CAP_LABELS: Record<string, string> = {
  comment: 'Comment', suggest: 'Suggest', edit: 'Edit', add_ac: 'Add ACs',
  request_review: 'Request review', review: 'Review', request_changes: 'Request changes',
  approve: 'Approve', waive_ac: 'Waive ACs', manage_sharing: 'Manage access', delete: 'Delete',
};
const CAP_ORDER = Object.keys(CAP_LABELS);

export function SpecParticipantsPanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const [data, setData] = useState<Resp | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!docId) return;
    setLoading(true);
    let cancelled = false;
    apiFetch<Resp>(`/repos/${owner}/${repo}/documents/${docId}/participants`)
      .then((r) => { if (!cancelled) setData(r); })
      .catch(() => { if (!cancelled) setData(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo, docId]);

  const me = data?.me;
  const myCaps = me?.capabilities ?? [];
  const canManage = myCaps.includes('manage_sharing');
  const shownCaps = CAP_ORDER.filter((c) => myCaps.includes(c));

  return (
    <div className="rounded-lg border p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-sm font-medium">
          <Users className="h-4 w-4 text-muted-foreground" /> Participants
        </div>
        {/* Add / manage access — gated on the `manage_sharing` capability from the resolver. */}
        {canManage && <ShareDialog owner={owner} repo={repo} docId={docId} />}
      </div>

      {loading && !data ? (
        <div className="flex justify-center py-4"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
      ) : !data ? (
        <p className="text-xs text-muted-foreground">Couldn&apos;t load participants.</p>
      ) : (
        <div className="space-y-3">
          {me && (
            <div className="rounded-md bg-muted/40 p-2">
              <div className="flex items-center gap-2 text-sm">
                <span className="font-medium">You</span>
                {me.role && <Badge variant="secondary" className="h-5 text-[10px] capitalize">{me.role}</Badge>}
                <span className="text-xs capitalize text-muted-foreground">{me.type}</span>
              </div>
              {shownCaps.length > 0 ? (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {shownCaps.map((c) => (
                    <span key={c} className="rounded border bg-background px-1.5 py-0.5 text-[10px] text-muted-foreground">
                      {CAP_LABELS[c]}
                    </span>
                  ))}
                </div>
              ) : (
                <p className="mt-1 text-[11px] text-muted-foreground">Read-only access.</p>
              )}
            </div>
          )}

          <div className="space-y-1">
            {data.participants.map((p) => (
              <div key={`${p.user_id}-${p.source}`} className="flex items-center gap-2 rounded-md px-1 py-1 text-sm">
                {p.type === 'agent'
                  ? <Bot className="h-4 w-4 shrink-0 text-[hsl(var(--copper))]" />
                  : <UserIcon className="h-4 w-4 shrink-0 text-muted-foreground" />}
                <span className="min-w-0 flex-1 truncate">{p.username}</span>
                {p.source === 'author' && <span className="text-[10px] text-muted-foreground">author</span>}
                {p.role && <Badge variant="outline" className="h-5 text-[10px] capitalize">{p.role}</Badge>}
              </div>
            ))}
            {data.participants.length === 0 && <p className="text-xs text-muted-foreground">No one else yet.</p>}
          </div>

          <p className="text-[11px] text-muted-foreground">
            Agents can author but never approve or manage — accountability stays with people.
          </p>
        </div>
      )}
    </div>
  );
}
