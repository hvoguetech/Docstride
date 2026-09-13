'use client';

// Full-page structure editor for one document type — the modal became a page (Types redesign).

import { useParams } from 'next/navigation';
import { TypeEditor } from '../type-editor';

export default function TypeEditorPage() {
  const { slug, categorySlug } = useParams<{ slug: string; categorySlug: string }>();
  return <TypeEditor slug={slug} categorySlug={categorySlug} />;
}
