'use client';

import { useState, useEffect } from 'react';
import { getToken, API_URL } from './use-api';

export interface CurrentUser {
  id: string;
  username: string;
  email: string;
  avatarUrl?: string | null;
  isSuperadmin: boolean;
}

/**
 * Resolve the real signed-in user on the client from the localStorage Bearer token.
 *
 * Client components (the kanban board, etc.) previously hardcoded a demo `alice`
 * identity, which mislabeled every signed-in user — including Google sign-ins — as
 * alice. This hook calls /auth/me with the stored token so those views reflect who is
 * actually signed in. Returns { user: null } when there is no token (apiFetch/layout
 * handle redirecting to /login); callers should tolerate a null user while loading.
 */
export function useCurrentUser() {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const token = getToken();
      if (!token) {
        if (!cancelled) setLoading(false);
        return;
      }
      try {
        const res = await fetch(`${API_URL}/api/v1/auth/me`, {
          headers: { Authorization: `Bearer ${token}` },
        });
        if (res.ok) {
          const d = await res.json();
          if (!cancelled) {
            setUser({ id: d.id, username: d.username, email: d.email, avatarUrl: d.avatar_url,
                      isSuperadmin: !!d.is_superadmin });
          }
        }
      } catch {
        /* leave user null; data fetches will surface auth errors and redirect */
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  return { user, loading };
}
