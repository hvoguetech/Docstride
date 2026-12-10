/**
 * Who last set an issue's status: a person (person icon) or agent work / the workflow (robot icon).
 * From the issue's status_source / status_set_by / status_set_at / status_note (services/issue_status.py).
 * Nothing shows for issues whose status nobody has changed since this was recorded.
 */
import { Bot, User } from 'lucide-react';
import { cn } from '@/lib/utils';
import { relativeTime } from '@/lib/relative-time';

export type StatusSource = {
  source?: string | null;   // 'person' | 'agent' | 'auto'
  by?: string | null;
  at?: string | null;
  note?: string | null;
};

/** One line: "Moved by alice · 2h ago", "Moved by agent dev-bot · Handed off for review · 5m ago",
 * "Moved automatically · Picked up by alice · 1d ago". Empty when nothing is recorded. */
export function statusSourceText({ source, by, at, note }: StatusSource): string {
  if (!source) return '';
  const when = relativeTime(at).rel;
  const who =
    source === 'person' ? `Moved by ${by || 'a person'}`
    : source === 'agent' ? `Moved by agent ${by || ''}`.trim()
    : 'Moved automatically';
  return [who, source !== 'person' ? note : null, when].filter(Boolean).join(' · ');
}

export function StatusSourceIcon({ className, ...s }: StatusSource & { className?: string }) {
  if (!s.source) return null;
  const text = statusSourceText(s);
  const person = s.source === 'person';
  const Icon = person ? User : Bot;
  return (
    <span
      title={text}
      className={cn(
        'inline-grid h-4 w-4 shrink-0 place-items-center rounded-full',
        person
          ? 'bg-sky-100 text-sky-700 dark:bg-sky-950/60 dark:text-sky-300'
          : 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
        className,
      )}
    >
      <Icon aria-hidden className="h-2.5 w-2.5" strokeWidth={2.5} />
      <span className="sr-only">{text}</span>
    </span>
  );
}
