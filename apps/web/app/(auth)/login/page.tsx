import { Suspense } from 'react';
import Link from '@/components/app-link';
import { redirect } from 'next/navigation';
import { ArrowLeft, CheckCircle2 } from 'lucide-react';
import { getCurrentUser } from '@/lib/auth';
import { HeroCanvas } from '@/components/hero/hero-canvas';
import { LoginForm } from './login-form';
import { APP_NAME, DocstrideGlyph } from '@/components/brand/docstride-logo';

export default async function LoginPage() {
  // If user is already logged in, redirect to dashboard
  const user = await getCurrentUser();
  if (user) {
    redirect('/dashboard');
  }

  return (
    <div className="relative min-h-screen bg-[#05050b] text-white lg:grid lg:grid-cols-2">
      {/* Brand panel — animated canvas + value prop (desktop only) */}
      <div className="relative hidden overflow-hidden lg:block">
        <div className="absolute inset-0">
          <HeroCanvas />
        </div>
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-[#05050b] via-[#05050b]/50 to-transparent" />
        <div className="relative flex h-full flex-col justify-between p-12">
          <Link href="/" className="flex w-fit items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-primary to-primary/70 text-primary-foreground">
              <DocstrideGlyph size={22} />
            </div>
            <span className="font-semibold tracking-tight">{APP_NAME}</span>
          </Link>
          <div>
            <h1 className="max-w-md bg-gradient-to-br from-white to-primary/80 bg-clip-text text-4xl font-bold leading-tight tracking-tight text-transparent">
              Where specs become software.
            </h1>
            <p className="mt-3 max-w-sm text-sm text-white/60">
              Agents plan, build, and ship against your specs — every run traced, every
              decision accountable to a human.
            </p>
            <ul className="mt-6 space-y-2 text-sm text-white/70">
              {['Every run traced', 'Loop & token-burn detection', 'Human close-gate on every issue'].map(
                (t) => (
                  <li key={t} className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-primary" />
                    {t}
                  </li>
                ),
              )}
            </ul>
          </div>
        </div>
      </div>

      {/* Form panel */}
      <div className="flex min-h-screen items-center justify-center px-6 py-12 lg:min-h-0">
        <div className="w-full max-w-sm space-y-8">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 text-xs text-white/50 transition-colors hover:text-white"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to home
          </Link>

          {/* Mobile logo */}
          <div className="flex items-center gap-2 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-primary to-primary/70 text-primary-foreground">
              <DocstrideGlyph size={22} />
            </div>
            <span className="font-semibold tracking-tight">{APP_NAME}</span>
          </div>

          <div>
            <h2 className="text-2xl font-bold tracking-tight">Sign in to your account</h2>
            <p className="mt-2 text-sm text-white/50">
              Or{' '}
              <a href="/register" className="font-medium text-primary hover:text-primary">
                create a new account
              </a>
            </p>
          </div>

          <Suspense fallback={null}>
            <LoginForm />
          </Suspense>
        </div>
      </div>
    </div>
  );
}
