'use client';

import { useParams } from 'next/navigation';
import { DocumentsPage } from '@/features/documents/documents-page';

// Route: /workspaces/{slug}/docs — the page body lives in features/documents.
export default function Page() {
  const { slug } = useParams<{ slug: string }>();
  return <DocumentsPage slug={slug} />;
}
