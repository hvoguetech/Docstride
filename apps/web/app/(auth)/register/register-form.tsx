'use client';

import { useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { registerAction } from '@/lib/server-actions/auth';

const inputClass =
  'mt-1 border-white/15 bg-white/5 text-white placeholder:text-white/40 focus-visible:ring-indigo-400';

export function RegisterForm() {
  const [error, setError] = useState<string>('');
  const [isPending, startTransition] = useTransition();
  const router = useRouter();

  async function handleSubmit(formData: FormData) {
    const password = formData.get('password') as string;
    const confirmPassword = formData.get('confirmPassword') as string;

    if (password !== confirmPassword) {
      setError('Passwords do not match');
      return;
    }

    startTransition(async () => {
      setError('');

      const result = await registerAction(formData);

      if (result.success) {
        router.push('/dashboard');
        router.refresh();
      } else {
        setError(result.error || 'Registration failed');
      }
    });
  }

  return (
    <form action={handleSubmit} className="mt-8 space-y-6">
      <div className="space-y-4">
        <div>
          <Label htmlFor="username" className="text-white/80">Username</Label>
          <Input
            id="username"
            name="username"
            type="text"
            autoComplete="username"
            required
            className={inputClass}
            placeholder="Choose a username"
            pattern={"^[a-zA-Z0-9_\\-]+$"}
            title="Username can only contain letters, numbers, underscores, and hyphens"
          />
        </div>
        <div>
          <Label htmlFor="email" className="text-white/80">Email address</Label>
          <Input
            id="email"
            name="email"
            type="email"
            autoComplete="email"
            required
            className={inputClass}
            placeholder="Enter your email"
          />
        </div>
        <div>
          <Label htmlFor="password" className="text-white/80">Password</Label>
          <Input
            id="password"
            name="password"
            type="password"
            autoComplete="new-password"
            required
            className={inputClass}
            placeholder="Choose a password"
            minLength={8}
          />
          <p className="mt-1 text-sm text-white/40">
            Password must be at least 8 characters long
          </p>
        </div>
        <div>
          <Label htmlFor="confirmPassword" className="text-white/80">Confirm Password</Label>
          <Input
            id="confirmPassword"
            name="confirmPassword"
            type="password"
            autoComplete="new-password"
            required
            className={inputClass}
            placeholder="Re-enter your password"
            minLength={8}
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
          className="w-full bg-white font-semibold text-slate-900 hover:bg-indigo-50"
          disabled={isPending}
        >
          {isPending ? 'Creating account...' : 'Create account'}
        </Button>
      </div>
    </form>
  );
}
