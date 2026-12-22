'use client';

/**
 * Scoped styles for the block editor. The app has no Tailwind `prose` plugin (the read surface bakes
 * classes into its rendered HTML), so the editor — which emits classless semantic HTML — carries its
 * own typography here, tuned to match the reading surface, plus the callout / bubble / slash / handle
 * chrome. Everything is namespaced under `.doc-editor-wrap` and themed off CSS tokens so light/dark
 * both work with zero JS.
 */
export function EditorStyles() {
  return (
    <style>{`
.doc-editor-wrap { --doc-fg: hsl(var(--foreground)); --doc-muted: hsl(var(--muted-foreground)); }

/* — content typography (mirrors renderMarkdown) — */
.doc-editor { font-size: 15px; line-height: 1.7; color: var(--doc-fg); outline: none; min-height: 220px; }
.doc-editor > * + * { margin-top: 0.7em; }
/* An open comment box / thread sits IN the flow under its line (GitHub-style) — the text below moves down.
   It is UI, not document text: normal wrapping, UI type size, regular cursor and selection. */
.doc-editor .doc-inline-slot { margin: 10px 0 14px; max-width: 760px; white-space: normal; font-size: 14px; line-height: 1.5;
  cursor: auto; user-select: text; color: hsl(var(--foreground)); }
.doc-editor .doc-inline-slot p { margin: 0; }
.doc-editor li > .doc-inline-slot { list-style: none; }
.doc-editor h1 { font-size: 1.6rem; font-weight: 700; line-height: 1.25; letter-spacing: -0.01em; margin: 1.6rem 0 0.5rem; }
.doc-editor h2 { font-size: 1.28rem; font-weight: 650; line-height: 1.3; margin: 1.5rem 0 0.4rem; }
.doc-editor h3 { font-size: 1.08rem; font-weight: 650; margin: 1.1rem 0 0.3rem; }
.doc-editor h1:first-child, .doc-editor h2:first-child, .doc-editor h3:first-child, .doc-editor p:first-child { margin-top: 0; }
.doc-editor p { margin: 0.2rem 0; }
.doc-editor a { color: hsl(var(--primary)); text-decoration: underline; text-underline-offset: 2px; cursor: text; }
.doc-editor ul, .doc-editor ol { padding-left: 1.5rem; margin: 0.3rem 0; }
.doc-editor ul { list-style: disc; } .doc-editor ol { list-style: decimal; }
.doc-editor li { margin: 0.15rem 0; } .doc-editor li > p { margin: 0; }
.doc-editor blockquote { border-left: 3px solid hsl(var(--border)); padding-left: 0.9rem; color: var(--doc-muted); margin: 0.6rem 0; }
.doc-editor code { background: hsl(var(--muted)); padding: 0.1em 0.4em; border-radius: 5px; font-size: 0.86em; font-family: var(--font-geist-mono, ui-monospace, SFMono-Regular, Menlo, monospace); }
.doc-editor pre { background: hsl(var(--muted)); border: 1px solid hsl(var(--border)); border-radius: 10px; padding: 0.9rem 1rem; overflow-x: auto; margin: 0.7rem 0; font-size: 0.86rem; line-height: 1.55; }
.doc-editor pre code { background: none; padding: 0; font-size: inherit; }
.doc-editor hr { border: none; border-top: 1px solid hsl(var(--border)); margin: 1.3rem 0; }
.doc-editor img.doc-img { border-radius: 10px; margin: 0.6rem 0; max-width: 100%; border: 1px solid hsl(var(--border)); }
.doc-editor img.doc-img.ProseMirror-selectednode { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }

/* — placeholder (float trick: no layout shift, vanishes on type) — */
.doc-editor .doc-empty::before { content: attr(data-placeholder); float: left; height: 0; pointer-events: none; color: var(--doc-muted); opacity: 0.7; }

/* — anchored-comment highlight (CommentHighlights decoration) — matches the read surface's mark.doc-cmt,
     but the decoration wraps a <span>, so target the class rather than the element. */
.doc-editor .doc-cmt { background: hsl(var(--warning) / 0.24); border-radius: 4px; padding: 0 1px; cursor: pointer;
  -webkit-box-decoration-break: clone; box-decoration-break: clone; transition: background .12s ease; }
.doc-editor .doc-cmt:hover { background: hsl(var(--warning) / 0.4); }
.doc-editor .doc-cmt--resolved { background: hsl(var(--muted)); color: hsl(var(--muted-foreground)); }
/* Brief pulse when a thread is focused from the Comments rail (scroll-to + flash). */
.doc-editor .doc-cmt--flash { animation: doc-cmt-flash 1.3s ease; border-radius: 4px; }
@keyframes doc-cmt-flash { 0%,100% { box-shadow: 0 0 0 0 hsl(var(--warning) / 0); } 20% { box-shadow: 0 0 0 3px hsl(var(--warning) / 0.55); } 60% { box-shadow: 0 0 0 3px hsl(var(--warning) / 0.35); } }

/* — callouts are styled globally in globals.css (.doc-callout) so the editor and the read/preview
     surface render them identically; only the in-editor spacing tweak lives here. */
.doc-editor .doc-callout { margin: 0.8rem 0; }

/* — mermaid diagram node view — the card + toolbar chrome that's editor-only (the diagram render
     itself is styled globally in globals.css, shared with the read surface). */
.doc-mermaid-nv { position: relative; margin: 0.8rem 0; border: 1px solid hsl(var(--border)); border-radius: 12px; background: hsl(var(--card)); padding: 0.85rem; overflow-x: auto; }
.doc-mermaid-nv.is-selected { outline: 2px solid hsl(var(--primary)); outline-offset: 2px; }
.doc-mermaid-toolbar { display: flex; align-items: center; gap: 6px; margin-bottom: 0.6rem; }
.doc-mermaid-label { display: inline-flex; align-items: center; gap: 4px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; color: var(--doc-muted); }
.doc-mermaid-tbtn { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 8px; border-radius: 7px; border: 1px solid hsl(var(--border)); background: hsl(var(--background)); color: var(--doc-fg); font-size: 11.5px; font-weight: 600; cursor: pointer; transition: background .12s, color .12s, border-color .12s; }
.doc-mermaid-tbtn:first-of-type { margin-left: auto; }
.doc-mermaid-tbtn:hover { background: hsl(var(--muted)); }
.doc-mermaid-tbtn--danger:hover { color: hsl(var(--destructive)); border-color: hsl(var(--destructive) / 0.4); }

/* — tables (prosemirror-tables; the wrapper is what lets a wide table scroll) — */
.doc-editor .doc-table-wrap { overflow-x: auto; margin: 0.8rem 0; }
.doc-editor table { border-collapse: collapse; table-layout: fixed; width: 100%; font-size: 0.92em; }
.doc-editor th, .doc-editor td { border: 1px solid hsl(var(--border)); padding: 0.42rem 0.6rem; vertical-align: top; box-sizing: border-box; position: relative; min-width: 5em; }
.doc-editor th { background: hsl(var(--muted)); font-weight: 650; text-align: left; }
.doc-editor th > *, .doc-editor td > * { margin: 0; }
.doc-editor th > * + *, .doc-editor td > * + * { margin-top: 0.4em; }
/* prosemirror-tables paints cell selection with this class rather than the native highlight. */
.doc-editor .selectedCell::after { content: ''; position: absolute; inset: 0; background: hsl(var(--primary) / 0.14); pointer-events: none; }

/* — task lists (- [ ] / - [x]) — */
.doc-editor ul[data-type="taskList"] { list-style: none; padding-left: 0.15rem; margin: 0.4rem 0; }
.doc-editor ul[data-type="taskList"] li { display: flex; align-items: flex-start; gap: 0.5rem; margin: 0.15rem 0; }
.doc-editor ul[data-type="taskList"] li > label { flex-shrink: 0; display: flex; align-items: center; height: 1.7em; user-select: none; }
.doc-editor ul[data-type="taskList"] li > label input[type="checkbox"] { width: 15px; height: 15px; accent-color: hsl(var(--primary)); cursor: pointer; }
.doc-editor ul[data-type="taskList"] li > div { flex: 1 1 auto; min-width: 0; }
.doc-editor ul[data-type="taskList"] li[data-checked="true"] > div { color: var(--doc-muted); text-decoration: line-through; }

/* — selection bubble menu — */
.doc-bubble { display: flex; align-items: center; gap: 1px; padding: 3px; border: 1px solid hsl(var(--border)); background: hsl(var(--popover)); border-radius: 10px; box-shadow: var(--shadow-panel); }
.doc-bubble-btn { display: inline-flex; align-items: center; justify-content: center; height: 28px; min-width: 28px; padding: 0 6px; border-radius: 7px; color: var(--doc-muted); font-size: 12.5px; font-weight: 600; background: none; border: none; cursor: pointer; transition: background .12s, color .12s; }
.doc-bubble-btn:hover { background: hsl(var(--muted)); color: var(--doc-fg); }
.doc-bubble-btn.is-active { background: hsl(var(--accent)); color: hsl(var(--primary)); }
.doc-bubble-sep { width: 1px; height: 18px; margin: 0 3px; background: hsl(var(--border)); }
.doc-bubble-btn.is-disabled, .doc-bubble-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.doc-bubble-btn.is-disabled:hover, .doc-bubble-btn:disabled:hover { background: none; color: var(--doc-muted); }
/* the inline comment composer swaps the bubble to a column */
.doc-bubble-col { flex-direction: column; align-items: stretch; gap: 6px; padding: 8px; }
.doc-bubble-quote { max-width: 16rem; border-left: 2px solid hsl(var(--primary)); padding-left: 7px; font-size: 11.5px; line-height: 1.45; color: var(--doc-muted); }

/* — left-gutter block handle — */
/* The handle sits INSIDE the doc card's left padding (p-10 = 40px), not hanging off its edge: the
   two 16px buttons + 2px gap (34px) are offset to left:-37px, so the "+"/grip clear the text yet
   stay ~3px inside the card's left border. Height is set per-block to the first line's line-height
   (inline) and the buttons are vertically centred on it.
   The 3px padding-right is a TRANSPARENT HOVER BRIDGE filling the gap between the buttons' right
   edge and the text column (0), so moving the cursor from the line onto the handle never crosses
   un-tracked card padding — without it the wrap's mouseleave fired and the handle vanished before
   you could click it. */
/* — live co-editing: other people's cursors, selections and margin markers — */
.doc-editor .collaboration-cursor__caret { position: relative; margin-left: -1px; margin-right: -1px; border-left: 2px solid; border-right: 0; word-break: normal; pointer-events: none; }
.doc-editor .collaboration-cursor__label { position: absolute; left: -2px; top: -1.45em; padding: 1px 6px 2px; border-radius: 4px 4px 4px 0; color: #fff; font: 600 10.5px/1.3 Inter, ui-sans-serif, system-ui, sans-serif; white-space: nowrap; user-select: none; pointer-events: none; }
.doc-editor .collaboration-cursor__selection { border-radius: 2px; }
.doc-editor .collab-caret--flash .collaboration-cursor__label { animation: collab-flash 1.2s ease-out; }
@keyframes collab-flash { 0%,40% { transform: scale(1.25); } 100% { transform: scale(1); } }
.doc-live-marker { position: absolute; left: -59px; display: flex; align-items: center; height: 1.7em; z-index: 10; pointer-events: none; }
.doc-live-marker-avatar { display: grid; place-items: center; width: 20px; height: 20px; border-radius: 9999px; color: #fff; font: 600 8.5px/1 Inter, ui-sans-serif, system-ui, sans-serif; box-shadow: 0 0 0 2px hsl(var(--card)); }
.doc-handle { position: absolute; left: -37px; display: flex; align-items: center; gap: 2px; padding-right: 3px; z-index: 20; }
.doc-handle-btn { display: inline-flex; align-items: center; justify-content: center; height: 22px; width: 16px; border-radius: 6px; color: var(--doc-muted); background: none; border: none; cursor: pointer; transition: background .12s, color .12s; }
.doc-handle-btn:hover { background: hsl(var(--muted)); color: var(--doc-fg); }
.doc-handle-comment { width: 22px; background: hsl(var(--primary)); color: hsl(var(--primary-foreground)); box-shadow: 0 1px 2px rgb(0 0 0 / .15); }
.doc-handle-comment:hover { background: hsl(var(--primary)); color: hsl(var(--primary-foreground)); opacity: .9; }
.doc-handle-grip { cursor: grab; }
.doc-handle-grip:active { cursor: grabbing; }
/* the Dropcursor line while a block is being dragged to a new position */
.doc-editor .ProseMirror-dropcursor, .doc-editor-wrap .prosemirror-dropcursor-block { border-radius: 2px; }

/* — slash + block menus — */
.doc-slash, .doc-blockmenu { position: absolute; z-index: 50; min-width: 220px; max-height: 320px; overflow-y: auto; padding: 5px; border: 1px solid hsl(var(--border)); background: hsl(var(--popover)); border-radius: 12px; box-shadow: var(--shadow-panel); }
.doc-slash-empty { padding: 8px 10px; font-size: 12.5px; color: var(--doc-muted); }
.doc-slash-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 6px 8px; border-radius: 8px; text-align: left; background: none; border: none; cursor: pointer; }
.doc-slash-item.is-active, .doc-slash-item:hover { background: hsl(var(--accent)); }
.doc-slash-icon { display: inline-flex; align-items: center; justify-content: center; height: 30px; width: 30px; flex-shrink: 0; border-radius: 7px; border: 1px solid hsl(var(--border)); background: hsl(var(--card)); color: var(--doc-fg); }
.doc-slash-title { display: block; font-size: 13px; font-weight: 600; color: var(--doc-fg); }
.doc-slash-hint { display: block; font-size: 11.5px; color: var(--doc-muted); }

.doc-blockmenu { min-width: 176px; padding: 4px; }
.doc-blockmenu-rel { position: relative; }
.doc-blockmenu-sub { top: 0; left: 100%; margin-left: 4px; }
.doc-blockmenu-item { display: flex; align-items: center; gap: 8px; width: 100%; padding: 6px 8px; border-radius: 7px; font-size: 12.5px; font-weight: 500; color: var(--doc-fg); text-align: left; background: none; border: none; cursor: pointer; }
.doc-blockmenu-item:hover { background: hsl(var(--muted)); }
.doc-blockmenu-item.is-danger { color: hsl(var(--destructive)); }
.doc-blockmenu-item.is-danger:hover { background: hsl(var(--destructive) / 0.1); }
.doc-blockmenu-sep { display: block; height: 1px; margin: 4px 2px; background: hsl(var(--border)); }
    `}</style>
  );
}
