'use client';

/**
 * Typed artifacts — the editor registry. Maps each visual kind to its editor, viewer, starter
 * content and parsers. Every Editor/Viewer is loaded with next/dynamic (ssr: false) so a page
 * that never opens a diagram never downloads Mermaid, React Flow layouts or Excalidraw.
 */
import dynamic from 'next/dynamic';
import { Loader2, Workflow, Database, LayoutTemplate, PenTool, FileText } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import type {
  ArtifactKind, ContentByKind, EditorDefinition, EditorHostProps, ViewerProps, VisualKind,
  MermaidContent, DataModelContent, MockupContent, ExcalidrawContent,
} from './types';
import { VISUAL_KINDS } from './types';

function Loading() {
  return (
    <div className="flex h-full min-h-[160px] w-full items-center justify-center text-muted-foreground">
      <Loader2 className="h-5 w-5 animate-spin" />
    </div>
  );
}

const lazy = <P,>(loader: () => Promise<{ default: React.ComponentType<P> }>) =>
  dynamic(loader, { ssr: false, loading: Loading }) as React.ComponentType<P>;

const obj = (raw: unknown): Record<string, any> => {
  if (typeof raw === 'string') {
    try { return JSON.parse(raw) ?? {}; } catch { return {}; }
  }
  return raw && typeof raw === 'object' ? (raw as Record<string, any>) : {};
};

export const MERMAID_STARTER =
  'flowchart TD\n  A[Start] --> B{Decision}\n  B -->|Yes| C[Do it]\n  B -->|No| D[Skip]\n';

export const DATAMODEL_STARTER =
  'model User {\n  id    String @id @default(uuid())\n  email String @unique\n  name  String?\n  posts Post[]\n}\n\n' +
  'model Post {\n  id       String @id @default(uuid())\n  title    String\n  author   User   @relation(fields: [authorId], references: [id])\n  authorId String\n}\n';

export const MOCKUP_STARTER =
  '<!doctype html>\n<html><head><meta charset="utf-8"><style>body{font-family:system-ui;margin:0;padding:32px}</style></head>\n' +
  '<body>\n  <h1>New mockup</h1>\n  <p>Describe the screen, or ask an agent to draft it.</p>\n</body></html>\n';

const mermaid: EditorDefinition<'mermaid'> = {
  kind: 'mermaid',
  label: 'Mermaid diagram',
  description: 'Flowcharts, sequence, class, ER and state diagrams written as text.',
  icon: Workflow,
  empty: () => ({ source: MERMAID_STARTER }),
  fromJson: (raw) => ({ source: String(obj(raw).source ?? '') }),
  diffText: (v) => v.source,
  uploadAccept: '.mmd,.mermaid,.txt',
  fromUpload: (text) => ({ source: text }),
  Editor: lazy<EditorHostProps<MermaidContent>>(() => import('@/components/editors/mermaid/mermaid-editor')),
  Viewer: lazy<ViewerProps<MermaidContent>>(() => import('@/components/editors/mermaid/mermaid-viewer')),
};

const datamodel: EditorDefinition<'datamodel'> = {
  kind: 'datamodel',
  label: 'Data model',
  description: 'A Prisma schema shown as an ER diagram you can arrange and export.',
  icon: Database,
  empty: () => ({ source: DATAMODEL_STARTER, layout: {} }),
  fromJson: (raw) => {
    const o = obj(raw);
    return { source: String(o.source ?? ''), layout: o.layout && typeof o.layout === 'object' ? o.layout : {} };
  },
  diffText: (v) => v.source,
  uploadAccept: '.prisma,.txt',
  fromUpload: (text) => ({ source: text, layout: {} }),
  Editor: lazy<EditorHostProps<DataModelContent>>(() => import('@/components/editors/datamodel/datamodel-editor')),
  Viewer: lazy<ViewerProps<DataModelContent>>(() => import('@/components/editors/datamodel/datamodel-viewer')),
};

const mockup: EditorDefinition<'mockup'> = {
  kind: 'mockup',
  label: 'Mockup',
  description: 'An HTML screen, previewed safely in a sandbox, with before/after compare.',
  icon: LayoutTemplate,
  empty: () => ({ html: MOCKUP_STARTER }),
  fromJson: (raw) => ({ html: String(obj(raw).html ?? '') }),
  diffText: (v) => v.html,
  uploadAccept: '.html,.htm',
  fromUpload: (text) => ({ html: text }),
  Editor: lazy<EditorHostProps<MockupContent>>(() => import('@/components/editors/mockup/mockup-editor')),
  Viewer: lazy<ViewerProps<MockupContent>>(() => import('@/components/editors/mockup/mockup-viewer')),
};

const excalidraw: EditorDefinition<'excalidraw'> = {
  kind: 'excalidraw',
  label: 'Excalidraw drawing',
  description: 'A whiteboard for architecture sketches; can import Mermaid.',
  icon: PenTool,
  empty: () => ({ elements: [], appState: {}, files: {} }),
  fromJson: (raw) => {
    const o = obj(raw);
    return {
      elements: Array.isArray(o.elements) ? o.elements : [],
      appState: o.appState && typeof o.appState === 'object' ? o.appState : {},
      files: o.files && typeof o.files === 'object' ? o.files : {},
    };
  },
  diffText: () => null,
  uploadAccept: '.excalidraw,.json',
  fromUpload: (text) => {
    const o = obj(text);
    return {
      elements: Array.isArray(o.elements) ? o.elements : Array.isArray(o) ? (o as unknown[]) : [],
      appState: {},
      files: o.files && typeof o.files === 'object' ? o.files : {},
    };
  },
  Editor: lazy<EditorHostProps<ExcalidrawContent>>(() => import('@/components/editors/excalidraw/excalidraw-editor')),
  Viewer: lazy<ViewerProps<ExcalidrawContent>>(() => import('@/components/editors/excalidraw/excalidraw-viewer')),
};

const REGISTRY: { [K in VisualKind]: EditorDefinition<K> } = { mermaid, datamodel, mockup, excalidraw };

export function isVisualKind(kind: string | null | undefined): kind is VisualKind {
  return !!kind && (VISUAL_KINDS as string[]).includes(kind);
}

export function getEditor<K extends VisualKind>(kind: K): EditorDefinition<K> {
  return REGISTRY[kind] as EditorDefinition<K>;
}

export function listVisualEditors(): EditorDefinition[] {
  return VISUAL_KINDS.map((k) => REGISTRY[k] as EditorDefinition);
}

/** Icon for any kind (markdown documents keep the plain document icon). */
export function kindIcon(kind: ArtifactKind | string | null | undefined): LucideIcon {
  return isVisualKind(kind) ? REGISTRY[kind].icon : FileText;
}

export function kindLabel(kind: ArtifactKind | string | null | undefined): string {
  return isVisualKind(kind) ? REGISTRY[kind].label : 'Document';
}

export type { ContentByKind };
