/** Split markdown into plain-markdown and closed ```mermaid segments (for renderers without a code hook). */
export function splitMermaid(md: string): Array<{ type: 'md' | 'mermaid'; text: string }> {
  const out: Array<{ type: 'md' | 'mermaid'; text: string }> = [];
  const re = /^```mermaid[^\n]*\n([\s\S]*?)^```[ \t]*$/gm;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(md)) !== null) {
    if (m.index > last) out.push({ type: 'md', text: md.slice(last, m.index) });
    out.push({ type: 'mermaid', text: m[1] });
    last = m.index + m[0].length;
  }
  if (last < md.length) out.push({ type: 'md', text: md.slice(last) });
  return out.length ? out : [{ type: 'md', text: md }];
}
