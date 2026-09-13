'use client';

/**
 * MermaidEditorDialog — the popup where a person writes or edits a diagram. Left: the mermaid source
 * (the markup that's stored verbatim in the document as a ```mermaid fence). Right: a live preview
 * that re-renders as they type. A template picker seeds SDLC-shaped starters for people who don't know
 * mermaid by heart, and a link to the syntax docs.
 *
 * It owns NO document state — it's a controlled dialog: the opener passes the initial source and an
 * `onSave(source)` that knows whether to insert a new node or update an existing one. The editor is
 * modal, so the document can't change underneath a save.
 */

import { useEffect, useRef, useState } from 'react';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { MermaidDiagram } from './mermaid-diagram';
import { MERMAID_TEMPLATES, MERMAID_DOCS_URL } from '@/lib/mermaid';
import { ExternalLink, Workflow } from 'lucide-react';

export interface MermaidDialogState {
  /** Title shown in the dialog header ("Insert diagram" / "Edit diagram"). */
  title: string;
  /** Source to open with. */
  initialSource: string;
  /** Commit the edited source back to the document. */
  onSave: (source: string) => void;
}

export function MermaidEditorDialog({
  state,
  onClose,
}: {
  state: MermaidDialogState | null;
  onClose: () => void;
}) {
  const open = state != null;
  const [source, setSource] = useState('');
  // The preview renders a DEBOUNCED copy so every keystroke doesn't kick off a mermaid render.
  const [preview, setPreview] = useState('');
  // Retain the last open session so the header / button text don't flip to the fallback during the
  // close fade-out (when `state` is already null but the dialog is still animating away).
  const [shown, setShown] = useState<MermaidDialogState | null>(null);
  // A template pick that would overwrite existing source waits here for an IN-APP confirm (never a
  // native window.confirm) — see the strip rendered under the toolbar.
  const [pendingTemplate, setPendingTemplate] = useState<{ label: string; source: string } | null>(null);
  const taRef = useRef<HTMLTextAreaElement>(null);

  // Re-seed whenever a new editing session opens.
  useEffect(() => {
    if (state) {
      setShown(state);
      setSource(state.initialSource);
      setPreview(state.initialSource);
      setPendingTemplate(null);
    }
  }, [state]);

  // Debounce source → preview.
  useEffect(() => {
    const t = setTimeout(() => setPreview(source), 300);
    return () => clearTimeout(t);
  }, [source]);

  const useTemplate = (tplSource: string) => {
    setSource(tplSource);
    setPreview(tplSource);
    setPendingTemplate(null);
    taRef.current?.focus();
  };

  // Picking a template replaces the source. If there's already content (that isn't that same
  // template), ask first — with our OWN confirmation strip, not a browser dialog.
  const applyTemplate = (label: string, tplSource: string) => {
    if (source.trim() && source.trim() !== tplSource.trim()) {
      setPendingTemplate({ label, source: tplSource });
    } else {
      useTemplate(tplSource);
    }
  };

  const save = () => {
    const next = source.trim();
    const target = state ?? shown;
    if (!next || !target) return;
    target.onSave(next);
    onClose();
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    // Cmd/Ctrl+Enter saves. Tab inserts two spaces instead of leaving the field (mermaid is
    // indentation-friendly and people expect Tab to indent in a code box).
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save(); return; }
    if (e.key === 'Tab') {
      e.preventDefault();
      const ta = e.currentTarget;
      const { selectionStart: s, selectionEnd: en } = ta;
      const next = source.slice(0, s) + '  ' + source.slice(en);
      setSource(next);
      requestAnimationFrame(() => { ta.selectionStart = ta.selectionEnd = s + 2; });
    }
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent
        className="flex h-[78vh] max-h-[780px] w-[min(1040px,95vw)] max-w-none flex-col gap-0 overflow-hidden p-0"
        onOpenAutoFocus={(e) => { e.preventDefault(); taRef.current?.focus(); }}
      >
        <DialogHeader className="shrink-0 space-y-0 border-b border-border px-5 py-3.5 text-left">
          <DialogTitle className="flex items-center gap-2 text-[15px]">
            <Workflow className="h-4 w-4 text-primary" />
            {shown?.title ?? 'Diagram'}
          </DialogTitle>
          <DialogDescription className="mt-0.5 text-[12px]">
            Written in Mermaid and stored in the document as a <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">```mermaid</code> block.
          </DialogDescription>
        </DialogHeader>

        {/* Toolbar: template picker + syntax link */}
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-b border-border px-5 py-2.5">
          <label className="text-[12px] font-medium text-muted-foreground">Template</label>
          <select
            className="h-8 rounded-md border border-border bg-background px-2 text-[12.5px] outline-none focus:border-primary"
            value=""
            onChange={(e) => { const t = MERMAID_TEMPLATES.find((x) => x.id === e.target.value); if (t) applyTemplate(t.label, t.source); e.target.value = ''; }}
          >
            <option value="" disabled>Insert a starter…</option>
            {MERMAID_TEMPLATES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
          </select>
          <a
            href={MERMAID_DOCS_URL} target="_blank" rel="noopener noreferrer"
            className="ml-auto inline-flex items-center gap-1 text-[12px] font-medium text-muted-foreground hover:text-foreground"
          >
            Mermaid syntax <ExternalLink className="h-3 w-3" />
          </a>
        </div>

        {/* In-app confirm for a template that would overwrite existing source (replaces a native
            window.confirm). Appears only when a picked template would discard current content. */}
        {pendingTemplate && (
          <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-warning/30 bg-warning/10 px-5 py-2.5">
            <span className="text-[12.5px] text-foreground">
              Replace the current diagram with the <span className="font-semibold">{pendingTemplate.label}</span> template?
            </span>
            <div className="ml-auto flex items-center gap-2">
              <Button variant="ghost" size="sm" className="h-7 px-2.5" onClick={() => setPendingTemplate(null)}>Keep mine</Button>
              <Button size="sm" className="h-7 px-3" onClick={() => useTemplate(pendingTemplate.source)}>Replace</Button>
            </div>
          </div>
        )}

        {/* Two panes: source | live preview */}
        <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-2">
          <div className="flex min-h-0 flex-col border-b border-border md:border-b-0 md:border-r">
            <div className="shrink-0 px-5 pt-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Source</div>
            <textarea
              ref={taRef}
              value={source}
              onChange={(e) => setSource(e.target.value)}
              onKeyDown={onKeyDown}
              spellCheck={false}
              className="min-h-0 flex-1 resize-none bg-transparent px-5 pb-4 font-mono text-[13px] leading-[1.6] outline-none"
              placeholder="Write Mermaid here — e.g.  flowchart LR: A --> B  — or pick a template above."
            />
          </div>
          <div className="flex min-h-0 flex-col bg-muted/30">
            <div className="shrink-0 px-5 pt-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">Preview</div>
            <div className="min-h-0 flex-1 overflow-auto px-5 pb-4">
              <MermaidDiagram source={preview} className="doc-mermaid-dialog-preview" />
            </div>
          </div>
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-border px-5 py-3">
          <span className="mr-auto text-[11.5px] text-muted-foreground">
            <kbd className="rounded border border-border bg-muted px-1 font-mono">⌘/Ctrl</kbd> + <kbd className="rounded border border-border bg-muted px-1 font-mono">↵</kbd> to save
          </span>
          <Button variant="ghost" size="sm" className="h-8 px-3" onClick={onClose}>Cancel</Button>
          <Button size="sm" className="h-8 px-3.5" onClick={save} disabled={!source.trim()}>
            {shown?.title?.toLowerCase().startsWith('edit') ? 'Save diagram' : 'Insert diagram'}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
