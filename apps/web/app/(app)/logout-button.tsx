'use client';

import { useTransition } from 'react';
import { Button } from '@/components/ui/button';
import { logoutAction } from '@/lib/server-actions/auth';

export function LogoutButton() {
  const [isPending, startTransition] = useTransition();

  function handleLogout() {
    startTransition(async () => {
      // Clear the client-side Bearer token FIRST — logoutAction clears the httpOnly
      // cookie and then redirects, so anything after it won't run. Without this the
      // localStorage token would survive "sign out" and keep apiFetch authenticated.
      localStorage.removeItem('authToken');
      localStorage.removeItem('refreshToken');
      await logoutAction();
    });
  }

  return (
    <Button
      variant="outline"
      size="sm"
      onClick={handleLogout}
      disabled={isPending}
    >
      {isPending ? 'Signing out...' : 'Sign out'}
    </Button>
  );
}