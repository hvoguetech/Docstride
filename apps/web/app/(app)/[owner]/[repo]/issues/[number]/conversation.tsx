'use client';

/**
 * Conversation — comments and changes in one stream, filterable. Plan steps, progress and
 * questions live in the Work card, so they're left out here on purpose.
 */

import { useMemo, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { renderMarkdown } from '@/lib/markdown';
import { toast } from 'sonner';
import { Bot, Loader2, MessageSquare } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { ago } from './types';

interface Comment { id: string; body: string; kind?: string; created_at: string; author?: { username: string; user_type?: string | null } | null }
interface Change { id: string; event_type: string; actor: string | null; actor_type?: string | null; old_value?: string | null; new_value?: string | null; comment?: string | null; created_at: string; undone_at?: string | null }

const JOURNAL = new Set(['plan_updated', 'plan_step_updated', 'question_asked', 'question_answered', 'question_resolved', 'question_follow_up', 'run_started', 'run_completed']);

function changeText(c: Change): string {
  const base = c.event_type.replace(/_/g, ' ');
  if (c.event_type === 'created') return 'created this issue';
  if (c.old_value && c.new_value) return `${base}: ${c.old_value} → ${c.new_value}`;
  if (c.new_value) return `${base}: ${c.new_value}`;
  if (c.comment) return `${base} — ${c.comment}`;
  return base;
}

export function Conversation({ owner, repo, issueNumber, comments, changes, onPosted }: {
  owner: string; repo: string; issueNumber: number; comments: Comment[]; changes: Change[]; onPosted: () => void;
}) {
  const [filter, setFilter] = useState<'all' | 'comments' | 'changes'>('all');
  const [draft, setDraft] = useState('');
  const [posting, setPosting] = useState(false);

  const items = useMemo(() => {
    const cs = comments.filter((c) => (c.kind ?? 'comment') === 'comment').map((c) => ({ t: 'comment' as const, at: c.created_at, c }));
    const ch = changes.filter((c) => !JOURNAL.has(c.event_type)).map((c) => ({ t: 'change' as const, at: c.created_at, c }));
    const all = [...cs, ...ch].sort((a, b) => new Date(a.at).getTime() - new Date(b.at).getTime());
    return all.filter((x) => filter === 'all' || (filter === 'comments' ? x.t === 'comment' : x.t === 'change'));
  }, [comments, changes, filter]);

  const post = async () => {
    if (!draft.trim()) return;
    setPosting(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/issues/${issueNumber}/comments`, { method: 'POST', body: JSON.stringify({ body: draft.trim() }) });
      setDraft('');
      onPosted();
    } catch (e: any) { toast.error(e?.message || 'Could not post'); } finally { setPosting(false); }
  };

  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <h2 className="text-[13px] font-semibold">Conversation</h2>
        <div className="ml-2 flex gap-1">
          {(['all', 'comments', 'changes'] as const).map((f) => (
            <button key={f} type="button" onClick={() => setFilter(f)}
              className={`rounded-full px-2.5 py-0.5 text-[11px] ${filter === f ? 'bg-primary text-primary-foreground' : 'bg-muted text-muted-foreground hover:bg-muted/70'}`}>
              {f}
            </button>
          ))}
        </div>
      </div>
      <ol className="space-y-2">
        {items.length === 0 && <li className="text-[13px] text-muted-foreground">Nothing here yet.</li>}
        {items.map((x) => x.t === 'comment' ? (
          <li key={`c-${x.c.id}`} className="rounded-xl border bg-card">
            <div className="flex items-center gap-2 border-b px-4 py-2 text-[12px]">
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-muted text-[11px] font-semibold">
                {(x.c.author?.username ?? '?').charAt(0).toUpperCase()}
              </span>
              <span className="font-medium">{x.c.author?.username ?? 'someone'}</span>
              {x.c.author?.user_type === 'agent' && <span className="inline-flex items-center gap-0.5 rounded bg-indigo-50 px-1 text-[10px] text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300"><Bot className="h-3 w-3" />agent</span>}
              <span className="text-muted-foreground">commented {ago(x.c.created_at)}</span>
            </div>
            <div className="prose prose-sm max-w-none px-4 py-3 dark:prose-invert" dangerouslySetInnerHTML={{ __html: renderMarkdown(x.c.body || '') }} />
          </li>
        ) : (
          <li key={`e-${x.c.id}`} className="flex items-center gap-2 px-2 text-[12px] text-muted-foreground">
            <span className="h-1.5 w-1.5 rounded-full bg-border" />
            <span className="font-medium text-foreground">{x.c.actor ?? 'system'}</span>
            {(x.c.actor_type === 'agent' || x.c.actor_type === 'api_key') && <Bot className="h-3 w-3 text-indigo-600" />}
            <span className={x.c.undone_at ? 'line-through' : ''}>{changeText(x.c)}</span>
            {x.c.undone_at && <span>(undone)</span>}
            <span className="ml-auto shrink-0">{ago(x.c.created_at)}</span>
          </li>
        ))}
      </ol>
      <div className="rounded-xl border bg-card p-3">
        <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={3} placeholder="Write a comment… (progress, plans and questions go in the Work card)" className="text-[13px]" />
        <div className="mt-2 flex justify-end">
          <Button size="sm" onClick={post} disabled={posting || !draft.trim()} className="gap-1.5">
            {posting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <MessageSquare className="h-3.5 w-3.5" />} Comment
          </Button>
        </div>
      </div>
    </section>
  );
}
