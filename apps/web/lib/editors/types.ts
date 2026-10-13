/**
 * Typed artifacts — shared types for the editor registry (see ./registry.ts).
 *
 * A document's `artifact_kind` decides which editor opens it. `markdown` is the existing Tiptap
 * spec/document; every other kind stores editor-native JSON in the revision's `content_json`
 * (validated server-side in apps/api/app/core/artifact_kinds.py).
 */
import type { ComponentType } from 'react';
import type { LucideIcon } from 'lucide-react';

export type ArtifactKind = 'markdown' | 'mermaid' | 'datamodel' | 'mockup' | 'excalidraw';
export type VisualKind = Exclude<ArtifactKind, 'markdown'>;

export const VISUAL_KINDS: VisualKind[] = ['mermaid', 'datamodel', 'mockup', 'excalidraw'];

export interface MermaidContent { source: string }
export interface DataModelContent { source: string; layout: Record<string, { x: number; y: number }> }
export interface MockupContent { html: string }
export interface ExcalidrawContent {
  elements: readonly unknown[];
  appState: Record<string, unknown>;
  files: Record<string, unknown>;
}

export interface ContentByKind {
  mermaid: MermaidContent;
  datamodel: DataModelContent;
  mockup: MockupContent;
  excalidraw: ExcalidrawContent;
}

export type Theme = 'light' | 'dark';

/** Props every artifact editor receives (modelled on Nimbalyst's EditorHost contract). */
export interface EditorHostProps<T> {
  value: T;
  onChange: (next: T) => void;
  readOnly: boolean;
  theme: Theme;
}

/** Props for the read-only viewer used in thumbnails, the Design tab and history views. */
export interface ViewerProps<T> {
  value: T;
  theme: Theme;
  /** Compact = small thumbnail (Design tab cards). */
  compact?: boolean;
}

export interface EditorDefinition<K extends VisualKind = VisualKind> {
  kind: K;
  label: string;
  description: string;
  icon: LucideIcon;
  /** Starter content for a brand-new artifact. */
  empty: () => ContentByKind[K];
  /** Coerce whatever the API returned into this kind's content shape. */
  fromJson: (raw: unknown) => ContentByKind[K];
  /** Source text for version-history diffs (null when the kind has no text form). */
  diffText: (v: ContentByKind[K]) => string | null;
  /** File extensions accepted by "Upload a file" in the New Document dialog. */
  uploadAccept: string;
  /** Build content from an uploaded file's text. */
  fromUpload: (text: string) => ContentByKind[K];
  Editor: ComponentType<EditorHostProps<ContentByKind[K]>>;
  Viewer: ComponentType<ViewerProps<ContentByKind[K]>>;
}
