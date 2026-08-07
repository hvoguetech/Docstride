/**
 * Subscribe to a run's SSE timeline over `fetch` (not `EventSource`).
 *
 * Why fetch and not EventSource: EventSource can't set headers, so the JWT ends up in the URL
 * (`?token=…`) where it leaks into proxy/access logs. Fetch lets the token ride in the
 * `Authorization` header, and an `AbortSignal` gives the caller clean cancellation. The
 * `text/event-stream` body is parsed with `eventsource-parser` (handles multi-line data,
 * `event:`/`id:` fields, and `: keepalive` comments); each decoded JSON frame is handed to
 * `onFrame`. Resolves when the stream ends; rejects (AbortError) when aborted.
 *
 * Reusable by both the Spec Studio chat and the run inspector. Frame shapes: live control
 * (`connected` / `run_completed` / `reconciled`), token deltas (`thinking_delta` / `text_delta`,
 * carrying `text`), and persisted timeline rows (`id`, `seq`, `type`, `preview`, `payload`, …).
 */
import { EventSourceParserStream } from 'eventsource-parser/stream';
import { API_URL, getToken } from './use-api';

export interface RunFrame {
  type: string;
  // token-delta frames
  text?: string;
  // persisted-row frames
  id?: string;
  seq?: number;
  role?: string;
  tool_name?: string;
  preview?: string;
  payload?: unknown;
  is_error?: boolean;
  [k: string]: unknown;
}

export async function subscribeRunStream(
  runId: string,
  opts: { onFrame: (frame: RunFrame) => void; signal?: AbortSignal },
): Promise<void> {
  return subscribeEventStream(`/api/v1/runs/${runId}/stream`, opts);
}

/**
 * Generic SSE subscription over `fetch` for any `text/event-stream` endpoint (run stream, spec
 * session stream, …). Same transport/parsing as the run stream; the path is caller-supplied.
 */
export async function subscribeEventStream(
  path: string,
  opts: { onFrame: (frame: RunFrame) => void; signal?: AbortSignal },
): Promise<void> {
  const token = getToken();
  const res = await fetch(`${API_URL}${path}`, {
    headers: {
      Accept: 'text/event-stream',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    signal: opts.signal,
  });
  if (!res.ok || !res.body) throw new Error(`event stream failed (${res.status})`);

  const events = res.body
    .pipeThrough(new TextDecoderStream())
    .pipeThrough(new EventSourceParserStream());
  const reader = events.getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!value?.data) continue; // keepalive comment carries no data
      try {
        opts.onFrame(JSON.parse(value.data) as RunFrame);
      } catch {
        /* ignore a malformed frame — the persisted timeline is the source of truth */
      }
    }
  } finally {
    try {
      reader.releaseLock();
    } catch {
      /* already released */
    }
  }
}
