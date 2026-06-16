import { Badge } from '@/components/ui/badge';

// Reuses the same status palette as the Runs inspector so attempt outcomes read
// consistently across the app.
const OUTCOME_COLORS: Record<string, string> = {
  running: '#3B82F6',
  in_progress: '#3B82F6',
  succeeded: '#10B981',
  completed: '#10B981',
  success: '#10B981',
  passed: '#10B981',
  failed: '#EF4444',
  error: '#EF4444',
  blocked: '#EF4444',
  cancelled: '#94A3B8',
  canceled: '#94A3B8',
  pending: '#F59E0B',
  queued: '#F59E0B',
};

export function outcomeLabel(value?: string | null): string {
  if (!value) return 'unknown';
  return value.replace(/_/g, ' ');
}

export function OutcomeBadge({ value }: { value?: string | null }) {
  const key = (value || '').toLowerCase();
  const color = OUTCOME_COLORS[key] || '#94A3B8';
  return (
    <Badge
      variant="outline"
      className="text-[11px] font-medium capitalize"
      style={{ borderColor: color, color }}
    >
      {outcomeLabel(value)}
    </Badge>
  );
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString();
}

export function shortRunId(runId: string): string {
  return runId.length > 8 ? `${runId.slice(0, 8)}…` : runId;
}

/**
 * Render an arbitrary spec-diff value (description/title/status/metadata) as a
 * readable string. Objects are pretty-printed; null/empty render as an em dash.
 */
export function formatSpecValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'string') return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}
