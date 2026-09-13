'use client';

// Types — a top-level workspace surface (below Documents in the rail). A "type" is the set of
// sections a document starts with; the workspace adopts one SET of types at a time (a set = a
// methodology/workflow). This page is the redesigned index (TypesIndex); the full-page structure
// editor lives at ./[categorySlug]. The old /document-templates settings route redirects here.

import { TypesIndex } from './types-index';

export default function TypesPage() {
  return <TypesIndex />;
}
