'use client';

/**
 * Visual block registry. Maps each block kind to its fence language, editor, viewer, starter source
 * and the codec between the fence body and the editor's value. Every Editor/Viewer is loaded with
 * next/dynamic (ssr: false), so a document without such a block never downloads React Flow layouts
 * or Excalidraw.
 */
import dynamic from 'next/dynamic';
import { Loader2, Database, LayoutTemplate, PenTool } from 'lucide-react';
import type {
  BlockDefinition, BlockKind, EditorHostProps, ViewerProps,
  DataModelContent, MockupContent, ExcalidrawContent,
} from './types';
import { BLOCK_KINDS } from './types';

function Loading() {
  return (
    <div className="flex h-full min-h-[160px] w-full items-center justify-center text-muted-foreground">
      <Loader2 className="h-5 w-5 animate-spin" />
    </div>
  );
}

const lazy = <P,>(loader: () => Promise<{ default: React.ComponentType<P> }>) =>
  dynamic(loader, { ssr: false, loading: Loading }) as React.ComponentType<P>;

export const DATAMODEL_STARTER =
  'model User {\n  id    String @id @default(uuid())\n  email String @unique\n  name  String?\n  posts Post[]\n}\n\n' +
  'model Post {\n  id       String @id @default(uuid())\n  title    String\n  author   User   @relation(fields: [authorId], references: [id])\n  authorId String\n}\n';

export const MOCKUP_STARTER =
  '<!doctype html>\n<html><head><meta charset="utf-8"><style>body{font-family:system-ui;margin:0;padding:32px}</style></head>\n' +
  '<body>\n  <h1>New mockup</h1>\n  <p>Describe the screen, or ask an agent to draft it.</p>\n</body></html>\n';

const datamodel: BlockDefinition<'datamodel'> = {
  kind: 'datamodel',
  lang: 'datamodel',
  label: 'Data model',
  hint: 'Prisma schema drawn as an ER diagram',
  keywords: 'data model schema prisma entity erd er database tables relations sql',
  icon: Database,
  starter: () => DATAMODEL_STARTER,
  // Layout isn't persisted in the fence (the ER diagram auto-arranges), so the fence stays pure Prisma.
  fromSource: (source) => ({ source, layout: {} }),
  toSource: (v) => v.source,
  Editor: lazy<EditorHostProps<DataModelContent>>(() => import('@/components/editors/datamodel/datamodel-editor')),
  Viewer: lazy<ViewerProps<DataModelContent>>(() => import('@/components/editors/datamodel/datamodel-viewer')),
};

const mockup: BlockDefinition<'mockup'> = {
  kind: 'mockup',
  lang: 'mockup',
  label: 'Mockup',
  hint: 'HTML screen, previewed in a sandbox',
  keywords: 'mockup html ui screen wireframe prototype page layout design',
  icon: LayoutTemplate,
  starter: () => MOCKUP_STARTER,
  fromSource: (source) => ({ html: source }),
  toSource: (v) => v.html,
  Editor: lazy<EditorHostProps<MockupContent>>(() => import('@/components/editors/mockup/mockup-editor')),
  Viewer: lazy<ViewerProps<MockupContent>>(() => import('@/components/editors/mockup/mockup-viewer')),
};

const excalidraw: BlockDefinition<'excalidraw'> = {
  kind: 'excalidraw',
  lang: 'excalidraw',
  label: 'Drawing',
  hint: 'Excalidraw whiteboard sketch',
  keywords: 'drawing excalidraw whiteboard sketch draw architecture canvas freehand',
  icon: PenTool,
  starter: () => JSON.stringify({ elements: [] }),
  fromSource: (source) => {
    try {
      const o = JSON.parse(source || '{}') ?? {};
      return {
        elements: Array.isArray(o.elements) ? o.elements : [],
        appState: o.appState && typeof o.appState === 'object' ? o.appState : {},
        files: {},
      };
    } catch {
      return { elements: [], appState: {}, files: {} };
    }
  },
  // Stored inline as ONE compact JSON line: live elements only (deleted ones dropped), and no pasted
  // images — their binary `files` would bloat the document text, so image elements are left out.
  toSource: (v) => {
    const elements = (v.elements as { isDeleted?: boolean; type?: string }[])
      .filter((e) => !e.isDeleted && e.type !== 'image');
    const bg = v.appState?.viewBackgroundColor;
    return JSON.stringify(bg ? { elements, appState: { viewBackgroundColor: bg } } : { elements });
  },
  Editor: lazy<EditorHostProps<ExcalidrawContent>>(() => import('@/components/editors/excalidraw/excalidraw-editor')),
  Viewer: lazy<ViewerProps<ExcalidrawContent>>(() => import('@/components/editors/excalidraw/excalidraw-viewer')),
};

const REGISTRY: { [K in BlockKind]: BlockDefinition<K> } = { datamodel, mockup, excalidraw };

export function getBlock<K extends BlockKind>(kind: K): BlockDefinition<K> {
  return REGISTRY[kind] as BlockDefinition<K>;
}

export function listBlocks(): BlockDefinition[] {
  return BLOCK_KINDS.map((k) => REGISTRY[k] as BlockDefinition);
}

/** The block kind for a fence language (```datamodel → 'datamodel'), or null for ordinary code. */
export function blockKindForLang(lang: string | null | undefined): BlockKind | null {
  const l = (lang || '').trim().toLowerCase();
  return (BLOCK_KINDS as string[]).includes(l) ? (l as BlockKind) : null;
}
