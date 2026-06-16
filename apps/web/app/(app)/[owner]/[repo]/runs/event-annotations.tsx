'use client';

/**
 * EventAnnotations (nhi.10) — human "why" notes pinned to a single trace event.
 *
 * Reads/writes GET|POST /api/v1/runs/{runId}/events/{eventId}/annotations.
 * Rendered inside an expanded EventStep body. The collapsed-row count badge is
 * driven by {@link useAnnotationCount}, which shares the same TanStack query key
 * so a successful add invalidates and updates both the inline list and the badge.
 */

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Loader2, MessageSquarePlus, StickyNote, User } from 'lucide-react';
import type { EventAnnotation, EventAnnotationsResponse } from './types';
import { formatDateTime } from './run-helpers';

function annotationsKey(runId: string, eventId: string) {
  return ['run-event-annotations', runId, eventId] as const;
}

/** Shared fetcher so the badge and the inline list use one cache entry. */
function annotationsQueryOptions(runId: string, eventId: string, enabled: boolean) {
  return {
    queryKey: annotationsKey(runId, eventId),
    queryFn: () =>
      apiFetch<EventAnnotationsResponse>(
        `/runs/${runId}/events/${eventId}/annotations`
      ),
    enabled,
  };
}

/**
 * Annotation count for the collapsed summary row. Only fetches when `enabled`
 * (the step has been expanded at least once is the caller's choice) so a long
 * timeline doesn't fire one request per row on mount.
 */
export function useAnnotationCount(
  runId: string,
  eventId: string,
  enabled: boolean
): number {
  const { data } = useQuery<EventAnnotationsResponse>(
    annotationsQueryOptions(runId, eventId, enabled)
  );
  return data?.total ?? 0;
}

function AnnotationRow({ annotation }: { annotation: EventAnnotation }) {
  return (
    <div className="rounded border bg-muted/40 p-2">
      <div className="mb-1 flex items-center gap-1.5 text-[10px] text-muted-foreground">
        <User className="h-3 w-3" />
        <span className="font-medium text-foreground">
          {annotation.author_name || 'Unknown'}
        </span>
        {annotation.created_at && <span>· {formatDateTime(annotation.created_at)}</span>}
      </div>
      <p className="whitespace-pre-wrap break-words text-[12px] leading-relaxed text-foreground">
        {annotation.body}
      </p>
    </div>
  );
}

export function EventAnnotations({
  runId,
  eventId,
}: {
  runId: string;
  eventId: string;
}) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState('');
  const [open, setOpen] = useState(false);

  const { data, isLoading, isError, error } = useQuery<EventAnnotationsResponse>(
    annotationsQueryOptions(runId, eventId, true)
  );

  const mutation = useMutation({
    mutationFn: (body: string) =>
      apiFetch<EventAnnotation>(
        `/runs/${runId}/events/${eventId}/annotations`,
        { method: 'POST', body: JSON.stringify({ body }) }
      ),
    onSuccess: () => {
      setDraft('');
      setOpen(false);
      queryClient.invalidateQueries({ queryKey: annotationsKey(runId, eventId) });
    },
  });

  const annotations = data?.annotations ?? [];

  return (
    <div className="space-y-2 border-t pt-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-muted-foreground">
          <StickyNote className="h-3 w-3" />
          Annotations{annotations.length > 0 ? ` (${annotations.length})` : ''}
        </div>
        {!open && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-6 gap-1 px-2 text-[11px]"
            onClick={() => setOpen(true)}
          >
            <MessageSquarePlus className="h-3 w-3" />
            Add note
          </Button>
        )}
      </div>

      {isLoading ? (
        <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading notes…
        </div>
      ) : isError ? (
        <p className="text-[11px] text-red-600 dark:text-red-400">
          {(error as Error)?.message || 'Failed to load annotations'}
        </p>
      ) : annotations.length === 0 && !open ? (
        <p className="text-[11px] italic text-muted-foreground">
          No notes yet — explain why this step matters.
        </p>
      ) : (
        <div className="space-y-1.5">
          {annotations.map((a) => (
            <AnnotationRow key={a.id} annotation={a} />
          ))}
        </div>
      )}

      {open && (
        <div className="space-y-2">
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="Why did the agent do this? What should a reviewer know?"
            className="min-h-[64px] text-[12px]"
            autoFocus
          />
          {mutation.isError && (
            <p className="text-[11px] text-red-600 dark:text-red-400">
              {(mutation.error as Error)?.message || 'Failed to save note'}
            </p>
          )}
          <div className="flex items-center gap-2">
            <Button
              type="button"
              size="sm"
              className="h-7 px-3 text-[11px]"
              disabled={!draft.trim() || mutation.isPending}
              onClick={() => mutation.mutate(draft.trim())}
            >
              {mutation.isPending ? (
                <Loader2 className="mr-1 h-3 w-3 animate-spin" />
              ) : null}
              Save note
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-3 text-[11px]"
              disabled={mutation.isPending}
              onClick={() => {
                setOpen(false);
                setDraft('');
                mutation.reset();
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
