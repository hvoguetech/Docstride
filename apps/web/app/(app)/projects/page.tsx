'use client';

// The legacy All-Projects (repositories) hub was retired (atlas #661) — Products is now the spine of
// the workspace, and projects/repos hang off a product. Anyone landing here is forwarded to Products.
// Repos are still created via the product onboarding wizard or /repositories/new.

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function ProjectsRetiredRedirect() {
  const router = useRouter();
  useEffect(() => { router.replace('/products'); }, [router]);
  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
