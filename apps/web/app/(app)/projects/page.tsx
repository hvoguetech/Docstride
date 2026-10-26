'use client';

// The legacy All-Projects hub was retired (atlas #661) — repositories live at /repositories.
// Anyone landing here is forwarded there.

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2 } from 'lucide-react';

export default function ProjectsRetiredRedirect() {
  const router = useRouter();
  useEffect(() => { router.replace('/repositories'); }, [router]);
  return <div className="flex justify-center py-24"><Loader2 className="h-6 w-6 animate-spin text-muted-foreground" /></div>;
}
