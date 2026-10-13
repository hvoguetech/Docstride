'use client';

/**
 * A ```mermaid fence inside markdown (specs, the workspace reader, agent replies). Rendered
 * client-side in strict mode; mermaid itself is only downloaded when a page has a diagram.
 */
import { useState } from 'react';
import { Code2, Workflow } from 'lucide-react';
import { useThemeMode } from '../use-theme-mode';
import { MermaidDiagram } from './mermaid-diagram';

export function MermaidBlock({ source, onOpenAsDiagram }: { source: string; onOpenAsDiagram?: (source: string) => void }) {
  const theme = useThemeMode();
  const [showSource, setShowSource] = useState(false);
  return (
    <div className="not-prose my-3 rounded-md border bg-card">
      <div className="flex items-center gap-2 border-b px-3 py-1.5 text-[11px] text-muted-foreground">
        <Workflow className="h-3.5 w-3.5" /> Mermaid diagram
        <div className="flex-1" />
        <button type="button" className="inline-flex items-center gap-1 hover:text-foreground" onClick={() => setShowSource((v) => !v)}>
          <Code2 className="h-3.5 w-3.5" /> {showSource ? 'Diagram' : 'Source'}
        </button>
        {onOpenAsDiagram && (
          <button type="button" className="hover:text-foreground" onClick={() => onOpenAsDiagram(source)}>
            Open as diagram
          </button>
        )}
      </div>
      <div className="p-3">
        {showSource ? (
          <pre className="overflow-auto whitespace-pre font-mono text-xs">{source}</pre>
        ) : (
          <MermaidDiagram source={source} theme={theme} />
        )}
      </div>
    </div>
  );
}

export { splitMermaid } from './split';

/** react-markdown `components` override: render ```mermaid code blocks as diagrams. */
export const mermaidMarkdownComponents = {
  code(props: any) {
    const { className, children, node: _node, ...rest } = props;
    if (/\blanguage-mermaid\b/.test(className || '')) {
      return <MermaidBlock source={String(children).replace(/\n$/, '')} />;
    }
    return <code className={className} {...rest}>{children}</code>;
  },
  pre(props: any) {
    const { children, node: _node, ...rest } = props;
    const child: any = Array.isArray(children) ? children[0] : children;
    if (child?.props && /\blanguage-mermaid\b/.test(child.props.className || '')) {
      return <>{children}</>;
    }
    return <pre {...rest}>{children}</pre>;
  },
};
