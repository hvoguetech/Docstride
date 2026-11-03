'use client';

/**
 * Stage rail — Spec → Ready → Routed → Building → Waiting → Hand-off → Done, derived server-side
 * (issue_next). The current stage carries its owner, so the rail itself says whose turn it is.
 */

import { Bot, Check, User } from 'lucide-react';
import type { NextView } from './types';

export function StageRail({ stage }: { stage: NextView['stage'] }) {
  const owner = stage.owner;
  const ownerText =
    owner.kind === 'you' ? 'your turn'
      : owner.kind === 'person' ? `${owner.username}'s turn`
        : owner.kind === 'agent' ? (owner.username?.endsWith(' agents') ? owner.username : `${owner.username} (agent)`)
          : stage.key === 'done' ? '' : 'nobody yet';
  return (
    <ol className="flex items-start gap-0">
      {stage.steps.map((s, i) => {
        const last = i === stage.steps.length - 1;
        const dot =
          s.state === 'done' ? 'border-emerald-500 bg-emerald-500 text-white'
            : s.state === 'current' ? 'border-indigo-500 bg-indigo-500 text-white ring-4 ring-indigo-500/20'
              : 'border-border bg-background text-muted-foreground';
        return (
          <li key={s.key} className="flex min-w-0 flex-1 flex-col items-start">
            <div className="flex w-full items-center">
              <span className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full border text-[10px] ${dot}`}>
                {s.state === 'done' ? <Check className="h-3 w-3" /> : i + 1}
              </span>
              {!last && <span className={`mx-1 h-px flex-1 ${s.state === 'done' ? 'bg-emerald-500' : 'bg-border'}`} />}
            </div>
            <span className={`mt-1.5 text-[12px] ${s.state === 'current' ? 'font-semibold text-foreground' : s.state === 'done' ? 'text-foreground/70' : 'text-muted-foreground'}`}>
              {s.label}
            </span>
            {s.state === 'current' && ownerText && (
              <span className={`mt-0.5 inline-flex items-center gap-1 text-[11px] ${owner.kind === 'you' ? 'font-medium text-amber-700 dark:text-amber-400' : 'text-muted-foreground'}`}>
                {owner.kind === 'agent' ? <Bot className="h-3 w-3" /> : owner.kind === 'nobody' ? null : <User className="h-3 w-3" />}
                {ownerText}
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}
