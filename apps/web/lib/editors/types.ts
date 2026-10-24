import type { ComponentType } from 'react';
import type { LucideIcon } from 'lucide-react';

/**
 * Visual blocks — rich editors that live INSIDE a document as fenced code blocks (```datamodel,
 * ```mockup, ```excalidraw), next to the existing ```mermaid diagram block. The fence body is the
 * block's source of truth, so a document stays one portable markdown file an agent can read and write.
 */
export type BlockKind = 'datamodel' | 'mockup' | 'excalidraw';

export const BLOCK_KINDS: BlockKind[] = ['datamodel', 'mockup', 'excalidraw'];

export interface DataModelContent { source: string; layout: Record<string, { x: number; y: number }> }
export interface MockupContent { html: string }
export interface ExcalidrawContent {
  elements: readonly unknown[];
  appState: Record<string, unknown>;
  files: Record<string, unknown>;
}

export interface ContentByKind {
  datamodel: DataModelContent;
  mockup: MockupContent;
  excalidraw: ExcalidrawContent;
}

export type Theme = 'light' | 'dark';

/** Props every block editor receives (modelled on Nimbalyst's EditorHost contract). */
export interface EditorHostProps<T> {
  value: T;
  onChange: (next: T) => void;
  readOnly: boolean;
  theme: Theme;
}

/** Props for the read-only viewer drawn in the document (editor node view + read view). */
export interface ViewerProps<T> {
  value: T;
  theme: Theme;
  /** Compact = small thumbnail. */
  compact?: boolean;
}

export interface BlockDefinition<K extends BlockKind = BlockKind> {
  kind: K;
  /** Fence info string, e.g. ```datamodel. */
  lang: string;
  label: string;
  /** One-line hint for the / menu. */
  hint: string;
  /** Extra search words for the / menu. */
  keywords: string;
  icon: LucideIcon;
  /** Fence body for a freshly inserted block. */
  starter: () => string;
  /** Fence body → editor value. Never throws (bad input → an empty value). */
  fromSource: (source: string) => ContentByKind[K];
  /** Editor value → fence body. */
  toSource: (value: ContentByKind[K]) => string;
  Editor: ComponentType<EditorHostProps<ContentByKind[K]>>;
  Viewer: ComponentType<ViewerProps<ContentByKind[K]>>;
}
