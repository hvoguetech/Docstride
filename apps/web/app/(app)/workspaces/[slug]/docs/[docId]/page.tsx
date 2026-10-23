'use client';

import { useParams } from 'next/navigation';
import { DocumentsPage } from '@/features/documents/documents-page';

// Route: /workspaces/{slug}/docs/{docId} — the Documents page with this item open.
export default function Page() {
  const { slug, docId } = useParams<{ slug: string; docId: string }>();
  return <DocumentsPage slug={slug} initialDocId={docId} />;
}
