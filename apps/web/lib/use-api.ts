'use client';

import { useState, useEffect, useCallback } from 'react';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

function getToken(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('authToken');
}

/**
 * Clear the client session and send the user to the login page.
 *
 * We deliberately do NOT auto-login with demo credentials here. Silently signing
 * everyone in as alice@example.com defeats multi-tenancy: a real (e.g. Google)
 * user with a momentarily-missing token, or a logged-out visitor, would be handed
 * alice's workspace. Missing/expired auth must route to /login, never to a demo user.
 */
function clearSessionAndRedirect() {
  if (typeof window === 'undefined') return;
  localStorage.removeItem('authToken');
  localStorage.removeItem('refreshToken');
  // Route through /logout (a Route Handler) so the httpOnly authToken COOKIE is cleared
  // server-side too. Going straight to /login would leave the cookie intact, and the login
  // page ("already logged in" → /dashboard) would bounce a token-less client back into the
  // app forever. Guard both paths so we don't re-enter the redirect.
  const path = window.location.pathname;
  if (path !== '/login' && path !== '/logout') {
    window.location.href = '/logout';
  }
}

export async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getToken();
  if (!token) {
    clearSessionAndRedirect();
    throw new Error('Not authenticated');
  }

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
    Authorization: `Bearer ${token}`,
  };

  const res = await fetch(`${API_URL}/api/v1${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    // Token expired or invalid — drop the session and bounce to login.
    clearSessionAndRedirect();
    throw new Error('Unauthorized');
  }

  if (res.status === 204) return undefined as T;

  const data = await res.json();
  if (!res.ok) {
    // Attach the HTTP status so callers can branch (e.g. show an "owner-only" note on 403).
    const err = new Error(data.detail || `API Error ${res.status}`);
    (err as Error & { status?: number }).status = res.status;
    // A few conflicts carry a machine-readable `code` (e.g. "track_changed") so a page can offer a way out
    // instead of only showing the message.
    if (typeof data.code === 'string') (err as Error & { code?: string }).code = data.code;
    throw err;
  }
  return data as T;
}

export function useApi<T>(path: string | null, deps: any[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refetch = useCallback(async () => {
    if (!path) { setLoading(false); return; }
    setLoading(true);
    setError(null);
    try {
      const result = await apiFetch<T>(path);
      setData(result);
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [path, ...deps]);

  useEffect(() => {
    refetch();
  }, [refetch]);

  return { data, loading, error, refetch };
}

export { getToken, API_URL };