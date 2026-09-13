import { requireAuth } from '@/lib/auth';

// First-run onboarding is chromeless — no app rail/shell. It still requires a session
// (a signed-in user with, typically, an auto-provisioned workspace) exactly like the app.
export default async function OnboardingLayout({ children }: { children: React.ReactNode }) {
  await requireAuth();
  return <div className="min-h-screen bg-background text-foreground">{children}</div>;
}
