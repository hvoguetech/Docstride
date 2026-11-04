'use client';

/**
 * Canonical document view (the design's "isDoc"). Every document open — deep link or a click through
 * the Documents surface — lands here. The Library context panel is provided by the app shell; this
 * renders the single DocumentView (breadcrumb + body card + AI-chat/Comments rail).
 */

import { useParams } from 'next/navigation';
import { DocumentView } from '@/components/documents/document-view';

export default function WorkspaceDocPage() {
  const { slug, docId } = useParams<{ slug: string; docId: string }>();
  // Keyed by id: each document tab gets a fresh view (no state carried over from the previous doc).
  return <DocumentView key={docId} slug={slug} docId={docId} />;
}
