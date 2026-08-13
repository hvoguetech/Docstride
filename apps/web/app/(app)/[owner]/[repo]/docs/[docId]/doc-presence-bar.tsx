'use client';

/**
 * DocPresenceBar — live "who's on this PRD right now" (Phase-2 of collaborative PRD writing).
 * Heartbeats every ~15s to the ephemeral presence endpoint (Redis, ~30s TTL) and shows avatars,
 * ringed green for whoever is actively editing (focus in a contenteditable/input). Best-effort:
 * any failure is silent. Hidden when you're alone so it never clutters the toolbar.
 */

import { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
import { Users } from 'lucide-react';

interface Present { user_id: string; name: string; editing: boolean; last_seen: number }

function editorFocused(): boolean {
  const el = typeof document !== 'undefined' ? (document.activeElement as HTMLElement | null) : null;
  if (!el) return false;
  return el.isContentEditable || el.tagName === 'TEXTAREA' || el.tagName === 'INPUT';
}

export function DocPresenceBar({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const [present, setPresent] = useState<Present[]>([]);
  const [you, setYou] = useState<string>('');

  useEffect(() => {
    if (!owner || !repo || !docId) return;
    let alive = true;
    const base = `/repos/${owner}/${repo}/documents/${docId}/presence`;
    const beat = async () => {
      try {
        const r = await apiFetch<{ present: Present[]; you: string }>(`${base}/heartbeat`, {
          method: 'POST', body: JSON.stringify({ editing: editorFocused() }),
        });
        if (alive) { setPresent(r.present || []); setYou(r.you); }
      } catch { /* presence is best-effort */ }
    };
    beat();
    const iv = setInterval(beat, 15000);
    return () => {
      alive = false;
      clearInterval(iv);
      apiFetch(`${base}/leave`, { method: 'POST' }).catch(() => {});
    };
  }, [owner, repo, docId]);

  if (present.length <= 1) return null;   // just you (or nobody yet) — don't clutter

  return (
    <div className="flex items-center gap-1.5" title={`${present.length} here now`}>
      <Users className="h-3.5 w-3.5 text-muted-foreground" />
      <div className="flex -space-x-1.5">
        {present.slice(0, 5).map((p) => (
          <Avatar
            key={p.user_id}
            className={`h-6 w-6 border-2 ${p.editing ? 'border-emerald-500' : 'border-background'}`}
            title={`${p.name}${p.user_id === you ? ' (you)' : ''} · ${p.editing ? 'editing' : 'viewing'}`}
          >
            <AvatarFallback className="text-[10px]">{(p.name || '?').charAt(0).toUpperCase()}</AvatarFallback>
          </Avatar>
        ))}
      </div>
      {present.length > 5 && <span className="text-xs text-muted-foreground">+{present.length - 5}</span>}
    </div>
  );
}
