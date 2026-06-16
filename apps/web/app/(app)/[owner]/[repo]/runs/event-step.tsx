'use client';

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '@/lib/use-api';
import { Badge } from '@/components/ui/badge';
import { ChevronRight, ChevronDown, AlertTriangle, StickyNote } from 'lucide-react';
import type { EventNode, RunEventBlobResponse } from './types';
import { pickRenderer } from './event-renderers';
import { EventAnnotations, useAnnotationCount } from './event-annotations';

/**
 * EventStep — recursive timeline row for a single run event.
 *
 * Row chrome (icon, badges, expand/collapse affordance, per-step error
 * highlighting, lazy `/blob` fetch on expand, and sub-agent nesting via
 * parent_event_id) lives here. The rich *body* for each known tool / event
 * type is delegated to a renderer chosen by {@link pickRenderer} (see
 * event-renderers.tsx — the nhi.7.2 seam). Adding a new tool view never
 * requires touching this component or the list/detail pages.
 */
export function EventStep({
  runId,
  node,
  depth = 0,
  highlighted = false,
  dimmed = false,
}: {
  runId: string;
  node: EventNode;
  depth?: number;
  /** Replay cursor is on this step — draw a ring + accent. */
  highlighted?: boolean;
  /** Replay cursor hasn't reached this step yet — mute it. */
  dimmed?: boolean;
}) {
  const renderer = pickRenderer(node);
  const startExpanded = !renderer.collapsedByDefault;
  const [expanded, setExpanded] = useState(startExpanded);
  // Once a row has been opened, keep its annotation count live so the collapsed
  // badge stays accurate (and a collapsed long timeline doesn't fetch one-per-row
  // on mount). Default-open rows seed it true so their note panel is ready.
  const [annotationsTouched, setAnnotationsTouched] = useState(startExpanded);
  const hasChildren = node.children.length > 0;
  const Icon = renderer.icon;
  const label = renderer.label?.(node) ?? node.type ?? null;

  const annotationCount = useAnnotationCount(runId, node.id, annotationsTouched);

  // Lazily fetch the full payload blob only when expanded AND the event has one.
  const { data: blobResp, isLoading: blobLoading } = useQuery<RunEventBlobResponse>({
    queryKey: ['run-event-blob', runId, node.id],
    queryFn: () =>
      apiFetch<RunEventBlobResponse>(`/runs/${runId}/events/${node.id}/blob`),
    enabled: expanded && !!node.has_blob,
  });

  const toggle = () => {
    setExpanded((v) => {
      const next = !v;
      if (next) setAnnotationsTouched(true);
      return next;
    });
  };

  const hasDetail =
    !!node.has_blob ||
    node.payload != null ||
    (node.preview != null && node.preview !== '');

  return (
    <div>
      <div
        className={`rounded-md border text-sm transition-opacity ${
          highlighted
            ? 'border-primary ring-2 ring-primary/40 bg-primary/5'
            : node.is_error
            ? 'border-red-300 bg-red-50/60 dark:border-red-800 dark:bg-red-950/40'
            : 'bg-card'
        } ${dimmed ? 'opacity-40' : ''}`}
        style={{ marginLeft: depth * 20 }}
      >
        <button
          type="button"
          onClick={toggle}
          className="flex w-full items-start gap-2 px-3 py-2 text-left"
        >
          <span className="mt-0.5 shrink-0 text-muted-foreground">
            {/* Every row is expandable — even detail-less ones reveal the
                annotation panel so a reviewer can pin a "why" note anywhere. */}
            {expanded ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
          </span>

          <span className="mt-0.5 shrink-0 font-mono text-[11px] tabular-nums text-muted-foreground">
            #{node.seq}
          </span>

          <Icon
            className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${
              node.is_error ? 'text-red-500' : 'text-muted-foreground'
            }`}
          />

          <span className="min-w-0 flex-1 space-y-1">
            <span className="flex flex-wrap items-center gap-1.5">
              {label && (
                <Badge variant="outline" className="text-[10px]">
                  {label}
                </Badge>
              )}
              {node.tool_name && (
                <Badge variant="secondary" className="text-[10px] font-mono">
                  {node.tool_name}
                </Badge>
              )}
              {node.is_error && (
                <Badge variant="destructive" className="text-[10px]">
                  <AlertTriangle className="mr-1 h-3 w-3" />
                  error
                </Badge>
              )}
              {hasChildren && (
                <span className="text-[10px] text-muted-foreground">
                  {node.children.length} child
                  {node.children.length === 1 ? '' : 'ren'}
                </span>
              )}
              {annotationCount > 0 && (
                <Badge
                  variant="outline"
                  className="gap-1 border-amber-300 text-[10px] text-amber-700 dark:border-amber-700 dark:text-amber-300"
                >
                  <StickyNote className="h-3 w-3" />
                  {annotationCount}
                </Badge>
              )}
            </span>
            {!expanded && node.preview && (
              <span className="block truncate text-xs text-muted-foreground">
                {node.preview}
              </span>
            )}
          </span>

          <span className="mt-0.5 shrink-0 text-right text-[10px] text-muted-foreground">
            {node.tokens != null && <span className="block">{node.tokens} tok</span>}
            {node.duration_ms != null && (
              <span className="block">{node.duration_ms} ms</span>
            )}
          </span>
        </button>

        {expanded && (hasDetail || annotationsTouched) && (
          <div className="space-y-2 border-t px-3 py-2">
            {hasDetail && (
              <renderer.Body
                node={node}
                blob={blobResp?.content}
                blobLoading={blobLoading}
              />
            )}
            <EventAnnotations runId={runId} eventId={node.id} />
          </div>
        )}
      </div>

      {hasChildren && (
        <div className="mt-1.5 space-y-1.5 border-l border-dashed border-muted-foreground/20 pl-0">
          {node.children.map((child) => (
            <EventStep
              key={child.id}
              runId={runId}
              node={child}
              depth={depth + 1}
              highlighted={highlighted}
              dimmed={dimmed}
            />
          ))}
        </div>
      )}
    </div>
  );
}
