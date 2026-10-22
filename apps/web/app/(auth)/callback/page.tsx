'use client';

import { useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useRouter } from 'next/navigation';
import { establishSessionAction } from '@/lib/server-actions/auth';

/**
 * OAuth return target. The backend redirects here after a successful Google sign-in
 * with the tokens in the URL fragment (`#access_token=…&refresh_token=…`) — the
 * fragment is never sent to a server or written to access logs. We store the token
 * the same way the password login does (localStorage, for the Bearer apiFetch client)
 * AND hand it to a server action that writes the httpOnly session cookie, so the
 * server-rendered app layout resolves the real Google user instead of a demo fallback.
 */
export default function AuthCallbackPage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [message, setMessage] = useState('Signing you in…');

  useEffect(() => {
    const raw = window.location.hash.replace(/^#/, '');
    const params = new URLSearchParams(raw);
    const access = params.get('access_token');
    const refresh = params.get('refresh_token');

    if (access) {
      // New session: drop anything cached for a previous user (e.g. auth/me).
      queryClient.clear();
      localStorage.setItem('authToken', access);
      if (refresh) localStorage.setItem('refreshToken', refresh);
      // Drop the token out of the URL/history before navigating on.
      window.history.replaceState(null, '', '/callback');
      // Bridge the token into the server-side session cookie, THEN navigate so the
      // app layout's server render sees the cookie and shows the real user.
      establishSessionAction(access)
        .catch(() => {})
        .finally(() => {
          router.replace('/builder');
          router.refresh();
        });
    } else {
      setMessage('Sign-in failed — redirecting…');
      router.replace('/login?auth_error=exchange_failed');
    }
  }, [router]);

  return (
    <div className="flex min-h-screen items-center justify-center">
      <p className="text-sm text-muted-foreground">{message}</p>
    </div>
  );
}
