/**
 * Saving an Edit window (diagram, data model, mockup, drawing) back into its block.
 *
 * The block is found again when Save is pressed, not remembered from when the window opened. While a
 * window is open the editor can rebuild its block views (it did whenever the document also held a
 * data model), and a view that has been rebuilt can no longer write to the document — so writing
 * through it lost the edit without a word. Here the block is looked up in the live document: first at
 * the position it had when the window opened, otherwise the block of the same type whose source is
 * still what the window started from (the nearest one, if the same block appears twice).
 */
import type { Editor } from '@tiptap/react';

export function saveBlockSource(
  editor: Editor, typeName: string, original: string, hintPos: number | null | undefined, next: string,
): boolean {
  if (editor.isDestroyed) return false;
  const { doc } = editor.state;
  let target: number | null = null;
  if (hintPos != null && hintPos >= 0 && hintPos < doc.content.size) {
    const n = doc.nodeAt(hintPos);
    if (n && n.type.name === typeName && n.attrs.source === original) target = hintPos;
  }
  if (target == null) {
    let best = Infinity;
    doc.descendants((n, pos) => {
      if (n.type.name === typeName && n.attrs.source === original) {
        const d = hintPos == null ? 0 : Math.abs(pos - hintPos);
        if (d < best) { best = d; target = pos; }
      }
      return true;
    });
  }
  if (target == null) return false;
  const node = doc.nodeAt(target)!;
  if (node.attrs.source === next) return true;
  editor.view.dispatch(editor.state.tr.setNodeMarkup(target, undefined, { ...node.attrs, source: next }));
  return true;
}

/** The node view's position right now, or null if it can't say. */
export function currentPos(getPos: unknown): number | null {
  try {
    const p = typeof getPos === 'function' ? (getPos as () => number | undefined)() : undefined;
    return typeof p === 'number' ? p : null;
  } catch { return null; }
}
