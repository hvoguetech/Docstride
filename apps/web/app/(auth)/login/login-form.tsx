'use client';

import { useEffect, useState, useTransition } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useRouter, useSearchParams } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { establishSessionAction } from '@/lib/server-actions/auth';

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

const AUTH_ERRORS: Record<string, string> = {
  not_configured: 'Google sign-in is not configured yet.',
  consumer_account: 'Please sign in with your Google Workspace (company) account — personal Gmail is not allowed.',
  email_unverified: 'Your Google email address is not verified.',
  domain_mismatch: 'Account domain mismatch — please try again.',
  bad_state: 'Sign-in session expired. Please try again.',
  exchange_failed: 'Google sign-in failed. Please try again.',
  no_code: 'Google sign-in was cancelled.',
};

export function LoginForm() {
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();
  const queryClient = useQueryClient();
  const searchParams = useSearchParams();

  useEffect(() => {
    const code = searchParams.get('auth_error');
    if (code) setError(AUTH_ERRORS[code] || 'Google sign-in failed. Please try again.');
  }, [searchParams]);

  async function handleSubmit(formData: FormData) {
    startTransition(async () => {
      setError('');

      const email = formData.get('email') as string;
      const password = formData.get('password') as string;

      try {
        const res = await fetch(`${API_URL}/api/v1/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email, password }),
        });

        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          setError(data.detail || 'Invalid credentials');
          return;
        }

        const data = await res.json();

        // New session: drop anything cached for a previous user (e.g. auth/me).
        queryClient.clear();

        // Store token in localStorage (for the Bearer apiFetch client) and bridge it
        // into the httpOnly session cookie (so server components show the real user).
        localStorage.setItem('authToken', data.access_token);
        if (data.refresh_token) {
          localStorage.setItem('refreshToken', data.refresh_token);
        }
        await establishSessionAction(data.access_token).catch(() => {});

        // Return the user to where the auth guard intercepted them, if it's a safe
        // internal path; otherwise land on the app root.
        const next = searchParams.get('next');
        const dest = next && next.startsWith('/') && !next.startsWith('//') ? next : '/builder';
        router.push(dest);
        router.refresh();
      } catch (err) {
        setError('Unable to connect to server. Make sure the backend is running on port 4000.');
      }
    });
  }

  return (
    <form action={handleSubmit} className="mt-8 space-y-6">
      <div className="rounded-md shadow-sm space-y-4">
        <div>
          <Label htmlFor="email" className="text-white/80">Email address</Label>
          <Input
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            required
            className="mt-1 border-white/15 bg-white/5 text-white placeholder:text-white/40 focus-visible:ring-ring"
            placeholder="Enter your email"
          />
        </div>
        <div>
          <Label htmlFor="password" className="text-white/80">Password</Label>
          <Input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            className="mt-1 border-white/15 bg-white/5 text-white placeholder:text-white/40 focus-visible:ring-ring"
            placeholder="Enter your password"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-red-500/30 bg-red-950/40 p-4">
          <div className="text-sm text-red-200">{error}</div>
        </div>
      )}

      <div>
        <Button
          type="submit"
          className="w-full bg-white font-semibold text-slate-900 hover:bg-accent"
          disabled={isPending}
        >
          {isPending ? 'Signing in...' : 'Sign in'}
        </Button>
      </div>

      <div className="relative">
        <div className="absolute inset-0 flex items-center">
          <span className="w-full border-t border-white/15" />
        </div>
        <div className="relative flex justify-center text-xs">
          <span className="bg-[#05050b] px-2 text-white/40">or</span>
        </div>
      </div>

      <Button
        type="button"
        variant="outline"
        className="w-full border-white/20 bg-white/5 text-white hover:bg-white/10 hover:text-white"
        onClick={() => { window.location.href = `${API_URL}/api/v1/auth/google/login`; }}
      >
        <svg className="mr-2 h-4 w-4" viewBox="0 0 24 24" aria-hidden="true">
          <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.56c2.08-1.92 3.28-4.74 3.28-8.09Z" />
          <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.56-2.76c-.98.66-2.23 1.06-3.72 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23Z" />
          <path fill="#FBBC05" d="M5.84 14.1a6.6 6.6 0 0 1 0-4.2V7.06H2.18a11 11 0 0 0 0 9.88l3.66-2.84Z" />
          <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1A11 11 0 0 0 2.18 7.06l3.66 2.84C6.71 7.3 9.14 5.38 12 5.38Z" />
        </svg>
        Sign in with Google
      </Button>

      <div className="mt-4 text-center text-sm text-white/40">
        <p>Demo accounts:</p>
        <p>alice@example.com / password123</p>
        <p>bob@example.com / password123</p>
      </div>
    </form>
  );
}