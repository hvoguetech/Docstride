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
  return <DocumentView slug={slug} docId={docId} />;
}
