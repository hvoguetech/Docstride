import { describe, expect, it } from 'vitest';
import { splitMermaid } from './split';

describe('splitMermaid', () => {
  it('returns the whole text when there is no diagram', () => {
    expect(splitMermaid('# Hi\n\ntext')).toEqual([{ type: 'md', text: '# Hi\n\ntext' }]);
  });

  it('splits closed mermaid fences out of markdown', () => {
    const md = 'Intro\n\n```mermaid\nflowchart TD\n  A --> B\n```\n\nOutro';
    const parts = splitMermaid(md);
    expect(parts.map((p) => p.type)).toEqual(['md', 'mermaid', 'md']);
    expect(parts[1].text).toBe('flowchart TD\n  A --> B\n');
  });

  it('leaves an unclosed (still streaming) fence as markdown', () => {
    const md = 'Intro\n```mermaid\nflowchart TD\n  A --> B';
    expect(splitMermaid(md)).toEqual([{ type: 'md', text: md }]);
  });

  it('does not treat other code fences as diagrams', () => {
    const md = '```ts\nconst a = 1;\n```';
    expect(splitMermaid(md)).toEqual([{ type: 'md', text: md }]);
  });
});
