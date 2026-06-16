import { Badge } from '@/components/ui/badge';

const RUN_STATUS_COLORS: Record<string, string> = {
  running: '#3B82F6',
  in_progress: '#3B82F6',
  succeeded: '#10B981',
  completed: '#10B981',
  success: '#10B981',
  failed: '#EF4444',
  error: '#EF4444',
  cancelled: '#94A3B8',
  canceled: '#94A3B8',
  pending: '#F59E0B',
  queued: '#F59E0B',
};

export function runStatusLabel(status?: string | null) {
  if (!status) return 'unknown';
  return status.replace(/_/g, ' ');
}

export function RunStatusBadge({ status }: { status?: string | null }) {
  const key = (status || '').toLowerCase();
  const color = RUN_STATUS_COLORS[key] || '#94A3B8';
  return (
    <Badge
      variant="outline"
      className="text-[11px] font-medium capitalize"
      style={{ borderColor: color, color }}
    >
      {runStatusLabel(status)}
    </Badge>
  );
}

export function formatDateTime(value?: string | null): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString();
}

export function formatDuration(
  startedAt?: string | null,
  endedAt?: string | null
): string {
  if (!startedAt) return '—';
  const start = new Date(startedAt).getTime();
  const end = endedAt ? new Date(endedAt).getTime() : Date.now();
  if (Number.isNaN(start) || Number.isNaN(end)) return '—';
  let ms = Math.max(0, end - start);
  const h = Math.floor(ms / 3_600_000);
  ms -= h * 3_600_000;
  const m = Math.floor(ms / 60_000);
  ms -= m * 60_000;
  const s = Math.floor(ms / 1000);
  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

export function issueNumbers(beads?: { issue_number?: number | null }[]): number[] {
  if (!beads) return [];
  return beads
    .map((b) => b.issue_number)
    .filter((n): n is number => typeof n === 'number');
}
