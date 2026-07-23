'use client';

/**
 * Tool-specific step renderers (nhi.7.2).
 *
 * This module is the rich body layer that sits behind the EventStep seam from
 * nhi.7.1. `EventStep` owns the recursive row chrome (icon, badges, expand /
 * collapse affordance, sub-agent nesting via parent_event_id, and the lazy
 * `/blob` fetch). Each renderer here only draws the *expanded body* for a given
 * kind of event and decides its summary chrome (icon + how it labels itself).
 *
 * A renderer is picked by {@link pickRenderer} from `node.type` /
 * `node.tool_name`. To add a new tool: write a `RendererBody`, give it an icon
 * + label via `RENDERERS`, and wire it into `pickRenderer`.
 */

import type { ComponentType } from 'react';
import {
  Terminal,
  FileEdit,
  FilePlus2,
  FileText,
  Boxes,
  Brain,
  MessageSquare,
  Bot,
  User,
  Cpu,
  Wrench,
  Loader2,
  AlertTriangle,
} from 'lucide-react';
import type { EventNode } from './types';
import { Response } from '@/components/ai/response';

/** Props every renderer body receives. */
export interface RendererBodyProps {
  node: EventNode;
  /** Lazily-loaded full payload from /blob (string), if fetched + available. */
  blob: unknown;
  blobLoading: boolean;
}

export interface Renderer {
  /** Icon for the collapsed summary row. */
  icon: ComponentType<{ className?: string }>;
  /** Whether this kind of event should start collapsed (e.g. thinking). */
  collapsedByDefault?: boolean;
  /** A short, human label for the summary row (overrides type badge text). */
  label?: (node: EventNode) => string | null;
  /** The expanded body. */
  Body: ComponentType<RendererBodyProps>;
}

// --------------------------------------------------------------------------- //
// Shared primitives
// --------------------------------------------------------------------------- //

/** A mono code/output block. `error` tints it red. */
function Mono({
  children,
  error,
  className = '',
}: {
  children: React.ReactNode;
  error?: boolean;
  className?: string;
}) {
  return (
    <pre
      className={`max-h-80 overflow-auto whitespace-pre-wrap break-words rounded p-2 font-mono text-[11px] ${
        error
          ? 'bg-red-100/60 text-red-900 dark:bg-red-950/60 dark:text-red-200'
          : 'bg-muted/50'
      } ${className}`}
    >
      {children}
    </pre>
  );
}

function ShellLine({ command }: { command: string }) {
  return (
    <div className="flex items-start gap-2 rounded bg-zinc-900 p-2 font-mono text-[11px] text-zinc-100 dark:bg-zinc-950">
      <span className="select-none text-emerald-400">$</span>
      <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">{command}</span>
    </div>
  );
}

function FileHeader({
  path,
  badge,
}: {
  path: string;
  badge?: string;
}) {
  return (
    <div className="mb-2 flex items-center gap-2 text-xs">
      {badge && (
        <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-[10px] uppercase text-muted-foreground">
          {badge}
        </span>
      )}
      <span className="truncate font-mono text-foreground">{path}</span>
    </div>
  );
}

function LoadingBlob() {
  return (
    <div className="flex items-center gap-2 text-xs text-muted-foreground">
      <Loader2 className="h-3 w-3 animate-spin" /> Loading output…
    </div>
  );
}

/** Resolve the best "full output text" for an event: blob > preview. */
function outputText(node: EventNode, blob: unknown): string {
  if (typeof blob === 'string' && blob.length > 0) return blob;
  if (blob != null && typeof blob !== 'string') {
    try {
      return JSON.stringify(blob, null, 2);
    } catch {
      /* fall through */
    }
  }
  return node.preview ?? '';
}

function asRecord(payload: unknown): Record<string, unknown> | null {
  return payload && typeof payload === 'object' && !Array.isArray(payload)
    ? (payload as Record<string, unknown>)
    : null;
}

function str(v: unknown): string | null {
  return typeof v === 'string' ? v : null;
}

// --------------------------------------------------------------------------- //
// Output section: shared by tool renderers that have a tool result preview/blob
// --------------------------------------------------------------------------- //

function OutputSection({ node, blob, blobLoading }: RendererBodyProps) {
  const hasOutput = node.has_blob || (node.preview != null && node.preview !== '');
  if (!hasOutput) return null;
  if (node.has_blob && blobLoading) return <LoadingBlob />;
  const text = outputText(node, blob);
  if (!text) return null;
  return (
    <div className="space-y-1">
      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
        {node.is_error ? 'Error output' : 'Output'}
      </div>
      <Mono error={node.is_error}>{text}</Mono>
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Bash / bd
// --------------------------------------------------------------------------- //

function BashBody(props: RendererBodyProps) {
  const rec = asRecord(props.node.payload);
  const command = rec ? str(rec.command) : null;
  return (
    <div className="space-y-2">
      {command != null && <ShellLine command={command} />}
      {rec?.description ? (
        <p className="text-[11px] italic text-muted-foreground">{str(rec.description)}</p>
      ) : null}
      <OutputSection {...props} />
    </div>
  );
}

function bashCommand(node: EventNode): string | null {
  const rec = asRecord(node.payload);
  return rec ? str(rec.command) : null;
}

/** A Bash event whose command is a `bd ...` (beads) invocation. */
function isBeads(node: EventNode): boolean {
  if (node.tool_name && /bead/i.test(node.tool_name)) return true;
  const cmd = bashCommand(node);
  return !!cmd && /^\s*bd(\s|$)/.test(cmd);
}

function BeadsBody(props: RendererBodyProps) {
  const command = bashCommand(props.node);
  return (
    <div className="space-y-2">
      {command != null && (
        <div className="flex items-start gap-2 rounded border border-amber-300 bg-amber-50 p-2 font-mono text-[11px] text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
          <span className="select-none font-semibold">bd</span>
          <span className="min-w-0 flex-1 whitespace-pre-wrap break-words">
            {command.replace(/^\s*bd\s*/, '')}
          </span>
        </div>
      )}
      <OutputSection {...props} />
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Edit / Write — diff-ish view
// --------------------------------------------------------------------------- //

function EditBody({ node }: RendererBodyProps) {
  const rec = asRecord(node.payload);
  const filePath = rec ? str(rec.file_path) ?? str(rec.filePath) : null;
  const oldStr = rec ? str(rec.old_string) : null;
  const newStr = rec ? str(rec.new_string) : null;
  const content = rec ? str(rec.content) : null;

  return (
    <div className="space-y-2">
      <FileHeader path={filePath ?? '(unknown file)'} badge="edit" />
      {oldStr != null || newStr != null ? (
        <div className="overflow-hidden rounded border font-mono text-[11px]">
          {oldStr != null && (
            <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words border-b border-red-200 bg-red-50 p-2 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
              {oldStr
                .split('\n')
                .map((l) => `- ${l}`)
                .join('\n')}
            </pre>
          )}
          {newStr != null && (
            <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-words bg-emerald-50 p-2 text-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
              {newStr
                .split('\n')
                .map((l) => `+ ${l}`)
                .join('\n')}
            </pre>
          )}
        </div>
      ) : content != null ? (
        <Mono>{content}</Mono>
      ) : (
        <PayloadDump payload={node.payload} />
      )}
    </div>
  );
}

function WriteBody({ node }: RendererBodyProps) {
  const rec = asRecord(node.payload);
  const filePath = rec ? str(rec.file_path) ?? str(rec.filePath) : null;
  const content = rec ? str(rec.content) : null;
  return (
    <div className="space-y-2">
      <FileHeader path={filePath ?? '(unknown file)'} badge="write" />
      {content != null ? (
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words rounded border border-emerald-200 bg-emerald-50 p-2 font-mono text-[11px] text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200">
          {content}
        </pre>
      ) : (
        <PayloadDump payload={node.payload} />
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Read — file header + content preview (lazy)
// --------------------------------------------------------------------------- //

function ReadBody(props: RendererBodyProps) {
  const rec = asRecord(props.node.payload);
  const filePath = rec ? str(rec.file_path) ?? str(rec.filePath) : null;
  return (
    <div className="space-y-2">
      <FileHeader path={filePath ?? '(unknown file)'} badge="read" />
      {props.node.has_blob && props.blobLoading ? (
        <LoadingBlob />
      ) : (
        (() => {
          const text = outputText(props.node, props.blob);
          return text ? <Mono error={props.node.is_error}>{text}</Mono> : null;
        })()
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// thinking / message
// --------------------------------------------------------------------------- //

function ThinkingBody({ node, blob, blobLoading }: RendererBodyProps) {
  if (node.has_blob && blobLoading) return <LoadingBlob />;
  const text = outputText(node, blob) || str(node.payload) || '';
  return (
    <p className="whitespace-pre-wrap break-words text-[12px] italic leading-relaxed text-muted-foreground">
      {text}
    </p>
  );
}

const ROLE_BADGE: Record<string, string> = {
  assistant:
    'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200',
  user: 'bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200',
  system: 'bg-zinc-200 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-200',
};

function MessageBody({ node, blob, blobLoading }: RendererBodyProps) {
  if (node.has_blob && blobLoading) return <LoadingBlob />;
  const text = outputText(node, blob) || str(node.payload) || '';
  const role = node.role ?? 'assistant';
  return (
    <div className="space-y-1.5">
      <span
        className={`inline-block rounded px-1.5 py-0.5 text-[10px] font-medium uppercase ${
          ROLE_BADGE[role] ?? 'bg-muted text-muted-foreground'
        }`}
      >
        {role}
      </span>
      {/* Render agent prose as markdown (Streamdown) — code fences, lists, tables. */}
      <Response className="text-[12px] leading-relaxed text-foreground">{text}</Response>
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Generic / unknown — pretty-print payload + preview
// --------------------------------------------------------------------------- //

function PayloadDump({ payload }: { payload: unknown }) {
  if (payload == null) return null;
  return (
    <Mono>
      {typeof payload === 'string' ? payload : JSON.stringify(payload, null, 2)}
    </Mono>
  );
}

function GenericBody({ node, blob, blobLoading }: RendererBodyProps) {
  const hasPayload = node.payload != null;
  const showOutput =
    node.has_blob || (node.preview != null && node.preview !== '');
  return (
    <div className="space-y-2">
      {hasPayload && (
        <div className="space-y-1">
          <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
            Payload
          </div>
          <PayloadDump payload={node.payload} />
        </div>
      )}
      {showOutput &&
        (node.has_blob && blobLoading ? (
          <LoadingBlob />
        ) : (
          (() => {
            const text = outputText(node, blob);
            return text ? (
              <div className="space-y-1">
                <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                  {node.is_error ? 'Error output' : 'Output'}
                </div>
                <Mono error={node.is_error}>{text}</Mono>
              </div>
            ) : null;
          })()
        ))}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Registry + dispatcher
// --------------------------------------------------------------------------- //

const RENDERERS = {
  bash: { icon: Terminal, Body: BashBody, label: () => 'Bash' },
  beads: { icon: Boxes, Body: BeadsBody, label: () => 'tasks' },
  edit: { icon: FileEdit, Body: EditBody, label: () => 'Edit' },
  write: { icon: FilePlus2, Body: WriteBody, label: () => 'Write' },
  read: { icon: FileText, Body: ReadBody, label: () => 'Read' },
  thinking: {
    icon: Brain,
    Body: ThinkingBody,
    collapsedByDefault: true,
    label: () => 'thinking',
  },
  message: { icon: MessageSquare, Body: MessageBody, label: (n) => n.role ?? 'message' },
  generic: { icon: Wrench, Body: GenericBody },
} satisfies Record<string, Renderer>;

const ROLE_ICONS: Record<string, ComponentType<{ className?: string }>> = {
  user: User,
  assistant: Bot,
  system: Cpu,
  tool: Wrench,
};

/**
 * Choose a renderer for an event. Switches on tool_name (Bash/Edit/Write/Read,
 * bd-as-beads) and then on type (thinking/message), falling back to generic.
 */
export function pickRenderer(node: EventNode): Renderer {
  const tool = (node.tool_name ?? '').toLowerCase();

  if (isBeads(node)) return RENDERERS.beads;

  if (tool === 'bash') return RENDERERS.bash;
  if (tool === 'edit' || tool === 'multiedit') return RENDERERS.edit;
  if (tool === 'write') return RENDERERS.write;
  if (tool === 'read') return RENDERERS.read;

  const type = (node.type ?? '').toLowerCase();
  if (type === 'thinking') return RENDERERS.thinking;
  if (type === 'message') {
    const r = RENDERERS.message;
    // role-specific icon for the summary row
    const icon = node.role ? ROLE_ICONS[node.role] ?? r.icon : r.icon;
    return { ...r, icon };
  }

  // Tool we don't have a bespoke renderer for, but it's still a tool call.
  if (node.tool_name) return { ...RENDERERS.generic, icon: Wrench };

  return RENDERERS.generic;
}

export { AlertTriangle };
