'use client';

/**
 * The PRD half of the dashboard: what needs you, and every PRD on a pipeline from drafting to shipped.
 *
 * A PRD is a document in the Product Spec category. Its column comes from the spec's readiness
 * (draft → in review → approved for agents → being built → done); a document whose review is
 * requested counts as in review even before it's submitted for approval. Each card says what's
 * open on it (comments, a proposed revision, your review) and, once agents are on it, how much of
 * the work built from it is done (issues closed, acceptance criteria met).
 */

import Link from 'next/link';
import { ArrowRight, Bot, FileText, MessageSquare, Sparkles, UserCheck, Undo2 } from 'lucide-react';
import { relativeTime } from '@/lib/relative-time';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

export interface PrdRow {
  id: string;
  title: string;
  updated_at: string;
  status: string;
  category_slug?: string | null;
  owner_username?: string | null;
  parse_status?: string | null;
  readiness?: string | null;
  open_threads?: number;
  draft_by?: string | null;
  issues_total?: number;
  issues_closed?: number;
  acs_total?: number;
  acs_met?: number;
  waiting_on_me?: boolean;
}

export type PrdStage = 'drafting' | 'review' | 'ready' | 'building' | 'shipped';

export const STAGES: { key: PrdStage; label: string; hint: string }[] = [
  { key: 'drafting', label: 'Drafting', hint: 'Nothing being written' },
  { key: 'review', label: 'In review', hint: 'Nothing waiting on reviewers' },
  { key: 'ready', label: 'Ready for agents', hint: 'Nothing approved yet' },
  { key: 'building', label: 'Being built', hint: 'Agents aren\'t building any' },
  { key: 'shipped', label: 'Shipped', hint: 'Nothing shipped yet' },
];

/** A PRD: an authored Product Spec (uploaded files are knowledge, not specs). */
export const isPrd = (d: PrdRow) => d.category_slug === 'product-spec' && !d.parse_status;

export function stageOf(d: PrdRow): PrdStage {
  switch (d.readiness) {
    case 'done': return 'shipped';
    case 'in_progress': return 'building';
    case 'agent_ready': return 'ready';
    case 'in_review': return 'review';
    default: return d.status === 'in_review' ? 'review' : 'drafting';
  }
}

export type NeedReason = 'review' | 'revision' | 'sent_back';

/** Why this PRD needs `me`: my review is requested; or it's mine and an agent proposed a revision, or it was sent back. */
export function needsMe(d: PrdRow, me?: string | null): NeedReason | null {
  if (d.waiting_on_me) return 'review';
  const mine = !!me && d.owner_username === me;
  if (mine && d.draft_by && d.draft_by !== me) return 'revision';
  if (mine && d.readiness === 'needs_rework') return 'sent_back';
  return null;
}

const NEED_TEXT: Record<NeedReason, (d: PrdRow) => string> = {
  review: () => 'Your review is requested',
  revision: (d) => `${d.draft_by} proposed a revision`,
  sent_back: () => 'Sent back for rework',
};
const NEED_ICON = { review: UserCheck, revision: Bot, sent_back: Undo2 } as const;

const pct = (a = 0, b = 0) => (b > 0 ? Math.round((a / b) * 100) : 0);

export function PrdNeedsYou({ prds, me, slug }: { prds: PrdRow[]; me?: string | null; slug: string }) {
  const rows = prds.map((d) => ({ d, why: needsMe(d, me) })).filter((x): x is { d: PrdRow; why: NeedReason } => x.why != null);
  if (rows.length === 0) return null;
  return (
    <section aria-label="PRDs that need you" className="mb-4 overflow-hidden rounded-xl border border-amber-300/70 bg-amber-50/40 dark:border-amber-500/30 dark:bg-amber-500/5">
      <div className="flex h-10 items-center gap-2 border-b border-amber-300/50 px-4 dark:border-amber-500/20">
        <h2 className="text-[13px] font-semibold">Needs you</h2>
        <span className="pill pill-warn">{rows.length}</span>
      </div>
      {rows.map(({ d, why }) => {
        const Icon = NEED_ICON[why];
        return (
          <Link key={d.id} href={`/workspaces/${slug}/docs/${d.id}`} data-need={why}
            className="flex items-center gap-3 border-t border-border/60 px-4 py-2.5 transition-colors first:border-t-0 hover:bg-muted/40">
            <Icon aria-hidden className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
            <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{d.title || 'Untitled'}</span>
            <span className="shrink-0 text-[12px] text-muted-foreground">{NEED_TEXT[why](d)}</span>
            <ArrowRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
          </Link>
        );
      })}
    </section>
  );
}

function Bar({ label, done, total }: { label: string; done: number; total: number }) {
  return (
    <div className="mt-1.5">
      <div className="flex items-center justify-between text-[11px] text-muted-foreground">
        <span>{label}</span>
        <span className="tabular-nums">{done}/{total}</span>
      </div>
      <div className="mt-0.5 h-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-label={label}
        aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
        <div className="h-full rounded-full bg-emerald-600" style={{ width: `${pct(done, total)}%` }} />
      </div>
    </div>
  );
}

function PrdCard({ d, slug, me }: { d: PrdRow; slug: string; me?: string | null }) {
  const why = needsMe(d, me);
  const when = relativeTime(d.updated_at);
  return (
    <Link href={`/workspaces/${slug}/docs/${d.id}`} data-prd-card={d.id}
      className={cn('block rounded-lg border bg-card px-3 py-2.5 transition-colors hover:bg-muted/40',
        why ? 'border-amber-300 dark:border-amber-500/40' : 'border-border')}>
      <div className="flex items-start gap-2">
        <FileText aria-hidden className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
        <span className="line-clamp-2 min-w-0 flex-1 text-[13px] font-medium leading-snug">{d.title || 'Untitled'}</span>
      </div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
        {d.owner_username && <span>{d.owner_username}</span>}
        <span title={when.abs}>· {when.rel}</span>
        {d.readiness === 'needs_rework' && <span className="pill pill-warn">Sent back</span>}
        {(d.open_threads ?? 0) > 0 && (
          <span className="inline-flex items-center gap-0.5" title="Open comments">
            <MessageSquare aria-hidden className="h-3 w-3" />{d.open_threads}
          </span>
        )}
        {d.draft_by && <span className="pill pill-info" title="A proposed revision is waiting to be published">Revision · {d.draft_by}</span>}
        {d.waiting_on_me && <span className="pill pill-warn">Your review</span>}
      </div>
      {(d.issues_total ?? 0) > 0 && <Bar label="Issues closed" done={d.issues_closed ?? 0} total={d.issues_total ?? 0} />}
      {(d.acs_total ?? 0) > 0 && <Bar label="Criteria met" done={d.acs_met ?? 0} total={d.acs_total ?? 0} />}
    </Link>
  );
}

const PER_COLUMN = 4;

export function PrdPipeline({ prds, loading, slug, me, docsHref }: {
  prds: PrdRow[]; loading: boolean; slug: string | null; me?: string | null; docsHref: string;
}) {
  if (loading || !slug) {
    return (
      <div className="mb-4 grid gap-3 md:grid-cols-5">
        {STAGES.map((s) => <Skeleton key={s.key} className="h-[160px] rounded-xl" />)}
      </div>
    );
  }
  if (prds.length === 0) {
    return (
      <div className="mb-4 flex flex-col items-start gap-1 rounded-xl border border-dashed border-border px-4 py-5">
        <span className="mb-1 grid h-8 w-8 place-items-center rounded-lg bg-primary/10 text-primary"><Sparkles aria-hidden className="h-4 w-4" /></span>
        <p className="text-[13px] font-medium">No PRDs yet</p>
        <p className="max-w-xl text-[12.5px] text-muted-foreground">
          Brainstorm one with your agent (<code>/brainstorm-prd</code> in Claude Code or Antigravity) or write one in
          Documents. Each PRD shows up here from draft to shipped.
        </p>
        <Button size="sm" variant="outline" className="mt-2 gap-1.5" asChild>
          <Link href={docsHref}>Open Documents <ArrowRight className="h-4 w-4" /></Link>
        </Button>
      </div>
    );
  }
  const by = new Map<PrdStage, PrdRow[]>(STAGES.map((s) => [s.key, []]));
  for (const d of prds) by.get(stageOf(d))!.push(d);
  return (
    <div className="mb-4 grid gap-3 md:grid-cols-5" aria-label="PRDs by stage">
      {STAGES.map((s) => {
        const list = by.get(s.key)!;
        return (
          <section key={s.key} aria-label={s.label} data-stage={s.key} className="min-w-0 rounded-xl border border-border bg-muted/20 p-2">
            <div className="mb-2 flex items-baseline gap-1.5 px-1">
              <h3 className="text-[12.5px] font-semibold">{s.label}</h3>
              <span className="text-[12px] tabular-nums text-muted-foreground">{list.length}</span>
            </div>
            {list.length === 0 ? (
              <p className="px-1 pb-1 text-[11.5px] text-muted-foreground">{s.hint}</p>
            ) : (
              <div className="space-y-2">
                {list.slice(0, PER_COLUMN).map((d) => <PrdCard key={d.id} d={d} slug={slug} me={me} />)}
                {list.length > PER_COLUMN && (
                  <Link href={docsHref} className="block px-1 text-[12px] font-semibold text-primary hover:underline">
                    +{list.length - PER_COLUMN} more
                  </Link>
                )}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}
