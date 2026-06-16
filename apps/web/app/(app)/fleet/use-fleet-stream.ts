'use client';

import { useEffect, useRef, useState } from 'react';
import { API_URL, getToken } from '@/lib/use-api';

// Poll cadence used as a fallback when EventSource cannot connect (e.g. a proxy
// that buffers text/event-stream, or the browser hits its per-origin SSE cap).
const POLL_INTERVAL_MS = 5000;

/**
 * Subscribe to GET /api/v1/fleet/stream (nhi.12 SSE) and invoke `onChange` on
 * every fleet frame so the caller can refetch the authoritative snapshot.
 *
 * Reuses the nhi.5 run-stream pattern: EventSource takes the JWT as a ?token=
 * query param (it cannot set an Authorization header), control frames are
 * ignored beyond signalling liveness, and any data frame is treated as a hint.
 *
 * Liveness fallback: if the stream errors and never (re)connects, we drop to a
 * {@link POLL_INTERVAL_MS} poll so the dashboard still updates. The poll is torn
 * down again the moment the stream reconnects.
 *
 * @returns `connected` — true while an SSE stream is open (drives the LIVE pill).
 */
export function useFleetStream(onChange: () => void): { connected: boolean } {
  const [connected, setConnected] = useState(false);

  // Keep the latest callback in a ref so the effect doesn't re-open the stream
  // each render when the caller passes a fresh closure.
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  useEffect(() => {
    let closed = false;
    let pollTimer: ReturnType<typeof setInterval> | null = null;

    const stopPolling = () => {
      if (pollTimer != null) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    };

    const startPolling = () => {
      if (pollTimer != null || closed) return;
      pollTimer = setInterval(() => {
        if (!closed) onChangeRef.current();
      }, POLL_INTERVAL_MS);
    };

    const token = getToken();
    const url = new URL(`${API_URL}/api/v1/fleet/stream`);
    if (token) url.searchParams.set('token', token);

    const es = new EventSource(url.toString());

    es.onopen = () => {
      if (closed) return;
      setConnected(true);
      // Live again — the poll fallback is no longer needed.
      stopPolling();
    };

    es.onmessage = (msg) => {
      if (closed) return;
      // Keepalive comments (": keepalive") never fire onmessage, so any frame
      // here is a real fleet event (connected | run_opened | run_closed |
      // lock_released | mirrored run event). The snapshot is authoritative, so
      // we don't parse the body beyond confirming it's JSON-shaped.
      let type: string | undefined;
      try {
        type = JSON.parse(msg.data)?.type;
      } catch {
        return;
      }
      if (type === 'connected') {
        setConnected(true);
        return;
      }
      onChangeRef.current();
    };

    es.onerror = () => {
      if (closed) return;
      // EventSource auto-reconnects on transient errors; reflect the
      // disconnected state and lean on the poll until it comes back.
      setConnected(false);
      startPolling();
    };

    return () => {
      closed = true;
      stopPolling();
      setConnected(false);
      es.close();
    };
  }, []);

  return { connected };
}
