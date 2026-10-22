'use client';

import { useQuery } from '@tanstack/react-query';
import { getToken, API_URL } from './use-api';
import { queryKeys } from './query-keys';

export interface CurrentUser {
  id: string;
  username: string;
  email: string;
  avatarUrl?: string | null;
  isSuperadmin: boolean;
}

// Identity rarely changes mid-session; login clears the whole cache (see login-form/callback).
const CURRENT_USER_STALE_MS = 5 * 60_000;

function toCurrentUser(d: any): CurrentUser | null {
  if (!d) return null;
  return { id: d.id, username: d.username, email: d.email, avatarUrl: d.avatar_url,
           isSuperadmin: !!d.is_superadmin };
}

/**
 * Resolve the real signed-in user on the client from the localStorage Bearer token.
 *
 * Client components (the kanban board, etc.) previously hardcoded a demo `alice`
 * identity, which mislabeled every signed-in user — including Google sign-ins — as
 * alice. This hook calls /auth/me with the stored token so those views reflect who is
 * actually signed in. Returns { user: null } when there is no token (apiFetch/layout
 * handle redirecting to /login); callers should tolerate a null user while loading.
 *
 * Backed by TanStack Query under queryKeys.auth.me() so every consumer shares one cached
 * request instead of re-fetching /auth/me on each mount. The cache holds the raw API
 * payload (same shape useApiQuery(queryKeys.auth.me(), '/auth/me') stores); `select`
 * maps it to CurrentUser. Uses a raw fetch rather than apiFetch so a missing/invalid
 * token yields a null user instead of forcing a redirect.
 */
export function useCurrentUser() {
  const { data, isLoading } = useQuery({
    queryKey: queryKeys.auth.me(),
    queryFn: async () => {
      const token = getToken();
      if (!token) return null;
      const res = await fetch(`${API_URL}/api/v1/auth/me`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error(`auth/me failed: ${res.status}`);
      return res.json();
    },
    select: toCurrentUser,
    staleTime: CURRENT_USER_STALE_MS,
    retry: false,
  });

  return { user: data ?? null, loading: isLoading };
}
