/**
 * Typed artifacts + visual editors are on by default. Set NEXT_PUBLIC_ARTIFACT_EDITORS=false to
 * hide the new UI (kind picker, artifact editors, Design tab grid). Mermaid blocks inside
 * markdown keep rendering either way — they are read-only and need no backend support.
 */
export const ARTIFACT_EDITORS_ENABLED = process.env.NEXT_PUBLIC_ARTIFACT_EDITORS !== 'false';
