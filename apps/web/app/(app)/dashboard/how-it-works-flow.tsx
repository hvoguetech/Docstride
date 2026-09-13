'use client';

import { useEffect, useState } from 'react';
import {
  FileText,
  ShieldCheck,
  ClipboardList,
  CheckCircle2,
  Bot,
  CheckCircle,
} from 'lucide-react';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';

type Actor = 'You' | 'Agent';

interface FlowStep {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  desc: string;
  actor: Actor;
  gate?: boolean; // a human release gate (the accountability points)
}

// The canonical spec-driven flow: agents execute, humans release. The three `gate`
// steps are the human-only release points (approve spec, accept plan, close). This is a
// static explainer — a getting-started overview, not navigation — so the steps don't link
// anywhere (they described repo-scoped surfaces that no longer exist at the workspace level).
const STEPS: FlowStep[] = [
  {
    icon: FileText,
    title: 'Create Spec',
    actor: 'You',
    desc: 'Write or upload a PRD — it’s auto-structured into sections and acceptance criteria.',
  },
  {
    icon: ShieldCheck,
    title: 'Approve Spec',
    actor: 'You',
    gate: true,
    desc: 'Resolve advisor findings, then approve — the spec locks as an agent-ready contract.',
  },
  {
    icon: ClipboardList,
    title: 'Generate Plan',
    actor: 'Agent',
    desc: 'A code-grounded planner asks clarifying questions and drafts the work.',
  },
  {
    icon: CheckCircle2,
    title: 'Approve Plan',
    actor: 'You',
    gate: true,
    desc: 'Accept the plan — tasks are created and linked back to the spec.',
  },
  {
    icon: Bot,
    title: 'Agent Builds',
    actor: 'Agent',
    desc: 'An agent claims a ready task and implements against the acceptance criteria.',
  },
  {
    icon: CheckCircle,
    title: 'Verify & Close',
    actor: 'You',
    gate: true,
    desc: 'Acceptance criteria are verified in CI — then you close the work.',
  },
];

export function HowItWorksFlow() {
  // A highlight that walks down the steps to animate the flow (paused for users who
  // prefer reduced motion).
  const [active, setActive] = useState(0);

  useEffect(() => {
    const reduce =
      typeof window !== 'undefined' &&
      window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduce) return;
    const id = setInterval(() => setActive((i) => (i + 1) % STEPS.length), 2200);
    return () => clearInterval(id);
  }, []);

  return (
    <Card className="overflow-hidden">
      <CardHeader className="pb-3">
        <CardTitle className="text-base">How it works</CardTitle>
        <p className="text-xs text-muted-foreground">
          From spec to shipped — agents execute, humans release.
        </p>
      </CardHeader>
      <CardContent className="pt-1">
        <ol className="relative">
          {STEPS.map((step, i) => {
            const Icon = step.icon;
            const isActive = i === active;
            const reached = i <= active;
            const last = i === STEPS.length - 1;
            return (
              <li
                key={step.title}
                className="animate-in fade-in slide-in-from-left-2 fill-mode-both"
                style={{ animationDelay: `${i * 90}ms`, animationDuration: '500ms' }}
              >
                <div className="-mx-1.5 flex gap-3 rounded-md px-1.5">
                  {/* icon + connector rail */}
                  <div className="flex flex-col items-center">
                    <span
                      className={[
                        'flex h-9 w-9 shrink-0 items-center justify-center rounded-full border transition-all duration-500',
                        isActive
                          ? 'scale-110 border-transparent bg-primary text-primary-foreground shadow-md'
                          : reached
                            ? 'border-transparent bg-primary/15 text-primary'
                            : 'border-border bg-muted text-muted-foreground',
                        step.gate && !isActive ? 'ring-2 ring-amber-400/60' : '',
                      ].join(' ')}
                    >
                      <Icon className="h-4 w-4" />
                    </span>
                    {!last && (
                      <span
                        className={[
                          'my-1 w-px flex-1 transition-colors duration-500',
                          i < active ? 'bg-primary/40' : 'bg-border',
                        ].join(' ')}
                      />
                    )}
                  </div>

                  {/* label + description */}
                  <div className={`min-w-0 ${last ? 'pb-0' : 'pb-6'}`}>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-semibold leading-tight">{step.title}</span>
                      <span
                        className={[
                          'rounded px-1.5 py-0.5 text-[10px] font-medium',
                          step.actor === 'You'
                            ? 'bg-amber-100 text-amber-700 dark:bg-amber-500/15 dark:text-amber-400'
                            : 'bg-blue-100 text-blue-700 dark:bg-blue-500/15 dark:text-blue-400',
                        ].join(' ')}
                      >
                        {step.actor === 'You' ? (step.gate ? 'You · gate' : 'You') : 'Agent'}
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-muted-foreground">{step.desc}</p>
                  </div>
                </div>
              </li>
            );
          })}
        </ol>
      </CardContent>
    </Card>
  );
}
