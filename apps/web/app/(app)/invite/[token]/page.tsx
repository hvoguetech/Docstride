'use client';

// Invite landing (atlas #274). The email link points here (/invite/{token}). Auth is handled by the
// (app) layout — an unauthenticated visitor is bounced to /login and returns here. We preview the
// invite, then accepting joins the workspace with the invited role (membership ⇒ project access).

import { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from '@/components/app-link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Loader2, Mail, Building2, CheckCircle2, XCircle, AlertCircle } from 'lucide-react';

interface Preview {
  workspace_slug: string;
  workspace_name?: string | null;
  role: string;
  email: string;
  invited_by?: string | null;
  status: string;            // pending | expired | accepted | revoked
  valid: boolean;
  email_matches?: boolean | null;
}

const STATUS_COPY: Record<string, string> = {
  expired: 'This invitation has expired. Ask an admin to send a new one.',
  revoked: 'This invitation was revoked.',
  accepted: 'This invitation has already been accepted.',
};

export default function InvitePage() {
  const params = useParams();
  const token = params.token as string;
  const router = useRouter();

  const [preview, setPreview] = useState<Preview | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [accepting, setAccepting] = useState(false);
  const [acceptError, setAcceptError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<Preview>(`/invitations/${token}`)
      .then((p) => { if (!cancelled) setPreview(p); })
      .catch((e: any) => { if (!cancelled) setLoadError(e?.message || 'This invitation could not be found.'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [token]);

  async function accept() {
    setAccepting(true); setAcceptError(null);
    try {
      const res = await apiFetch<{ workspace_slug: string }>(`/invitations/${token}/accept`, { method: 'POST' });
      router.push(`/workspaces/${res.workspace_slug}`);
    } catch (e: any) {
      setAcceptError(e?.message || 'Could not accept the invitation.');
      setAccepting(false);
    }
  }

  return (
    <div className="mx-auto flex min-h-[70vh] max-w-lg items-center px-4">
      <Card className="w-full">
        {loading ? (
          <CardContent className="flex justify-center py-16"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></CardContent>
        ) : loadError || !preview ? (
          <>
            <CardHeader className="items-center text-center">
              <XCircle className="mb-1 h-8 w-8 text-muted-foreground" />
              <CardTitle>Invitation not found</CardTitle>
              <CardDescription>{loadError || 'This invite link is invalid.'}</CardDescription>
            </CardHeader>
            <CardContent className="flex justify-center"><Button variant="outline" asChild><Link href="/">Go to app</Link></Button></CardContent>
          </>
        ) : !preview.valid ? (
          <>
            <CardHeader className="items-center text-center">
              <AlertCircle className="mb-1 h-8 w-8 text-amber-500" />
              <CardTitle>Can&apos;t accept this invite</CardTitle>
              <CardDescription>{STATUS_COPY[preview.status] || 'This invitation is no longer valid.'}</CardDescription>
            </CardHeader>
            <CardContent className="flex justify-center">
              <Button variant="outline" asChild>
                <Link href={preview.status === 'accepted' && preview.workspace_slug ? `/workspaces/${preview.workspace_slug}` : '/'}>
                  {preview.status === 'accepted' ? 'Open workspace' : 'Go to app'}
                </Link>
              </Button>
            </CardContent>
          </>
        ) : preview.email_matches === false ? (
          <>
            <CardHeader className="items-center text-center">
              <Mail className="mb-1 h-8 w-8 text-muted-foreground" />
              <CardTitle>Wrong account</CardTitle>
              <CardDescription>
                This invite was sent to <span className="font-medium">{preview.email}</span>. Sign in with that
                address to join <span className="font-medium">{preview.workspace_name || preview.workspace_slug}</span>.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex justify-center gap-2">
              <Button variant="outline" asChild><Link href="/login">Switch account</Link></Button>
              <Button variant="ghost" asChild><Link href="/">Go to app</Link></Button>
            </CardContent>
          </>
        ) : (
          <>
            <CardHeader className="items-center text-center">
              <Building2 className="mb-1 h-8 w-8 text-primary" />
              <CardTitle>Join {preview.workspace_name || preview.workspace_slug}</CardTitle>
              <CardDescription>
                {preview.invited_by ? <>@{preview.invited_by} invited you</> : 'You&apos;ve been invited'} to join as{' '}
                <Badge variant="outline" className="ml-0.5 align-middle text-xs capitalize">{preview.role}</Badge>
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {acceptError && (
                <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{acceptError}</div>
              )}
              <Button className="w-full gap-1.5" onClick={accept} disabled={accepting}>
                {accepting ? <Loader2 className="h-4 w-4 animate-spin" /> : <CheckCircle2 className="h-4 w-4" />}
                Accept &amp; join
              </Button>
              <p className="text-center text-xs text-muted-foreground">Joining as {preview.email}</p>
            </CardContent>
          </>
        )}
      </Card>
    </div>
  );
}
