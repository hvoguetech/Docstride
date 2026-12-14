'use client';
/**
 * The issue's working sections as one line of buttons — Definition of done, Feedback, Agent work, Files — each
 * with its icon and a short status. A click opens that section in a dialog (the same section as before, with
 * all its actions), so the page stays short: title, description, then the activity.
 */
import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { toast } from 'sonner';
import { Bot, ListChecks, MessageSquare, Paperclip, SmilePlus } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { EmojiPicker } from '@/components/emoji-picker';
import { apiFetch } from '@/lib/use-api';
import { cn } from '@/lib/utils';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';

export type IssueTool = {
  key: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  /** Short status next to the label ("3/4", "2 open"…). */
  badge?: string | null;
  tone?: 'default' | 'good' | 'warn';
  title: string;
  description: string;
  render: () => ReactNode;
};

export const TOOL_ICONS = { done: ListChecks, feedback: MessageSquare, work: Bot, files: Paperclip };

/** Feedback and file counts for the buttons (the sections load the full details when opened). */
export function useIssueToolCounts(owner: string, repo: string, issueNumber: number, refreshKey: unknown) {
  const [feedbackOpen, setFeedbackOpen] = useState<number | null>(null);
  const [blockers, setBlockers] = useState(0);
  const [files, setFiles] = useState<number | null>(null);
  useEffect(() => {
    const base = `/repos/${owner}/${repo}/issues/${issueNumber}`;
    apiFetch<{ summary?: { open: number; blockers_open: number } }>(`${base}/feedback-items`)
      .then((r) => { setFeedbackOpen(r?.summary?.open ?? 0); setBlockers(r?.summary?.blockers_open ?? 0); })
      .catch(() => setFeedbackOpen(null));
    apiFetch<{ files: unknown[] }>(`${base}/files?peek=true`)
      .then((r) => setFiles(r?.files?.length ?? 0))
      .catch(() => setFiles(null));
  }, [owner, repo, issueNumber, refreshKey]);
  return { feedbackOpen, blockers, files };
}

export function IssueToolsBar({ tools, onClosed, extra, trailing }: { tools: IssueTool[]; onClosed?: () => void; extra?: ReactNode; trailing?: ReactNode }) {
  const [openKey, setOpenKey] = useState<string | null>(null);
  const current = tools.find((t) => t.key === openKey) ?? null;
  return (
    <>
      <TooltipProvider delayDuration={150}>
      <div role="group" aria-label="Issue sections" className="flex flex-wrap items-center gap-2">
        {/* Icons only; the name shows on hover (and is the button's accessible name). */}
        {tools.map((t) => (
          <Tooltip key={t.key}>
          <TooltipTrigger asChild>
          <button
            type="button"
            onClick={() => setOpenKey(t.key)}
            aria-haspopup="dialog"
            aria-label={t.badge ? `${t.label} (${t.badge})` : t.label}
            className={cn(
              'inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card text-[12.5px] font-medium text-foreground/85 outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring',
              t.badge ? 'px-2' : 'w-8 justify-center',
            )}
          >
            <t.icon aria-hidden className="h-4 w-4 text-muted-foreground" />
            {t.badge && (
              <span className={cn(
                'rounded-full px-1.5 py-px text-[11px] font-semibold tabular-nums',
                t.tone === 'good' ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300'
                  : t.tone === 'warn' ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300'
                  : 'bg-muted text-muted-foreground',
              )}>
                {t.badge}
              </span>
            )}
          </button>
          </TooltipTrigger>
          <TooltipContent side="top">{t.label}</TooltipContent>
          </Tooltip>
        ))}
        {extra}
        {trailing && <div className="ml-auto">{trailing}</div>}
      </div>
      </TooltipProvider>
      <Dialog open={!!current} onOpenChange={(o) => { if (!o) { setOpenKey(null); onClosed?.(); } }}>
        <DialogContent className="max-h-[85vh] max-w-3xl overflow-y-auto">
          {current && (
            <>
              <DialogHeader>
                <DialogTitle className="flex items-center gap-2 text-[16px]">
                  <current.icon aria-hidden className="h-4 w-4 text-muted-foreground" />
                  {current.title}
                </DialogTitle>
                <DialogDescription className="text-[12.5px]">{current.description}</DialogDescription>
              </DialogHeader>
              <div className="min-w-0">{current.render()}</div>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}

type Reaction = { emoji: string; count: number; mine: boolean; users: string[] };

/** Emoji reactions on the issue: a smiley button (opens the picker) and a chip per emoji — click a chip to add
 * or remove yours; hover it to see who reacted. */
export function IssueReactions({ owner, repo, issueNumber }: { owner: string; repo: string; issueNumber: number }) {
  const base = `/repos/${owner}/${repo}/issues/${issueNumber}/reactions`;
  const [reactions, setReactions] = useState<Reaction[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    apiFetch<{ reactions: Reaction[] }>(base).then((r) => setReactions(r?.reactions ?? [])).catch(() => {});
  }, [base]);
  const toggle = useCallback(async (emoji: string) => {
    // Show it at once; the server's answer replaces it.
    setReactions((cur) => {
      const hit = cur.find((r) => r.emoji === emoji);
      if (!hit) return [...cur, { emoji, count: 1, mine: true, users: [] }];
      const count = hit.count + (hit.mine ? -1 : 1);
      return count <= 0 ? cur.filter((r) => r.emoji !== emoji) : cur.map((r) => (r.emoji === emoji ? { ...r, count, mine: !r.mine } : r));
    });
    try {
      const res = await apiFetch<{ reactions: Reaction[] }>(base, { method: 'POST', body: JSON.stringify({ emoji }) });
      setReactions(res?.reactions ?? []);
    } catch (e: any) {
      toast.error(e?.message || 'Could not react');
      apiFetch<{ reactions: Reaction[] }>(base).then((r) => setReactions(r?.reactions ?? [])).catch(() => {});
    }
  }, [base]);

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <Tooltip>
          <TooltipTrigger asChild>
            <PopoverTrigger
              aria-label="Add reaction"
              className="grid h-8 w-8 place-items-center rounded-lg border border-border bg-card text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted"
            >
              <SmilePlus aria-hidden className="h-4 w-4" />
            </PopoverTrigger>
          </TooltipTrigger>
          <TooltipContent side="top">Add reaction</TooltipContent>
        </Tooltip>
        <PopoverContent align="start" className="w-auto p-0">
          <EmojiPicker onPick={(e) => { setOpen(false); toggle(e); }} />
        </PopoverContent>
      </Popover>
      {reactions.map((r) => (
        <button
          key={r.emoji}
          type="button"
          onClick={() => toggle(r.emoji)}
          aria-pressed={r.mine}
          title={r.users.length ? `${r.users.join(', ')} reacted with ${r.emoji}` : undefined}
          className={cn(
            'inline-flex h-8 items-center gap-1.5 rounded-full border px-2.5 text-[13px] outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring',
            r.mine ? 'border-primary/40 bg-primary/10 text-foreground' : 'border-border bg-card hover:bg-muted',
          )}
        >
          <span aria-hidden className="text-[15px] leading-none">{r.emoji}</span>
          <span className="text-[12px] font-semibold tabular-nums text-muted-foreground">{r.count}</span>
          <span className="sr-only">{r.mine ? 'Remove your reaction' : 'Add your reaction'}</span>
        </button>
      ))}
    </>
  );
}
