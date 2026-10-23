'use client';

import { useState, useRef } from 'react';
import { useParams } from 'next/navigation';
import { DocsSidebar } from '../docs-sidebar';
import { DocHeaderRow, DocWorkspace } from './doc-workspace';

// The document itself (toolbar, panels, editor, Spec Agent) lives in DocWorkspace so the Specs page
// can show it in place too; this route adds the explorer tree and the breadcrumb row around it.
export default function DocumentPage() {
  const params = useParams<{ owner: string; repo: string; docId: string }>();
  const owner = params.owner;
  const repo = params.repo;
  const docId = params.docId;
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [treeWidth, setTreeWidth] = useState(264);
  const dragging = useRef(false);
  const startDrag = (kind: 'tree') => (e: React.MouseEvent) => {
    e.preventDefault();
    dragging.current = true;
    const startX = e.clientX;
    const startTree = treeWidth;
    const onMove = (ev: MouseEvent) => {
      const dx = ev.clientX - startX;
      if (kind === 'tree') setTreeWidth(Math.min(560, Math.max(180, startTree + dx)));
    };
    const onUp = () => {
      dragging.current = false;
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', onUp);
      window.document.body.style.userSelect = '';
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', onUp);
    window.document.body.style.userSelect = 'none';
  };

  return (
    <div className="relative ml-[calc(50%-50cqw)] w-[100cqw] -mt-6 h-[calc(100vh-6rem)] flex bg-background overflow-hidden border-t">
      {/* Left: explorer tree (collapsible). The tree's doc links navigate in-place. */}
      {sidebarOpen && (
        <>
          <aside style={{ width: treeWidth }} className="hidden md:flex flex-col shrink-0 bg-muted/10 overflow-y-auto p-3">
            <DocsSidebar owner={owner} repo={repo} activeDocId={docId} />
          </aside>
          <div onMouseDown={startDrag('tree')} className="hidden md:block w-1 shrink-0 cursor-col-resize bg-border hover:bg-primary/40 transition-colors" title="Drag to resize" />
        </>
      )}

      <DocWorkspace
        owner={owner}
        repo={repo}
        docId={docId}
        header={
          <DocHeaderRow
            owner={owner}
            repo={repo}
            docId={docId}
            explorerOpen={sidebarOpen}
            onToggleExplorer={() => setSidebarOpen((v) => !v)}
          />
        }
      />
    </div>
  );
}
