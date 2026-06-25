'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';

/**
 * OAuth return target. The backend redirects here after a successful Google sign-in
 * with the tokens in the URL fragment (`#access_token=…&refresh_token=…`) — the
 * fragment is never sent to a server or written to access logs. We store the token
 * the same way the password login does (localStorage) and bounce to the app.
 */
export default function AuthCallbackPage() {
  const router = useRouter();
  const [message, setMessage] = useState('Signing you in…');

  useEffect(() => {
    const raw = window.location.hash.replace(/^#/, '');
    const params = new URLSearchParams(raw);
    const access = params.get('access_token');
    const refresh = params.get('refresh_token');

    if (access) {
      localStorage.setItem('authToken', access);
      if (refresh) localStorage.setItem('refreshToken', refresh);
      // Drop the token out of the URL/history before navigating on.
      window.history.replaceState(null, '', '/callback');
      router.replace('/');
      router.refresh();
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
