'use client';

// Spec preview (atlas — /preview): renders the LLM-generated, self-contained HTML prototype for a
// spec in a sandboxed iframe. The HTML is generated + stored server-side by `POST /studio/documents/
// {id}/preview` (the /preview chat command); this just fetches + displays it. refreshSignal re-fetches
// after a fresh generation. Empty until /preview has been run for the spec.

import { useEffect, useState } from 'react';
import { useApiQuery } from '@/lib/api-query';
import { Loader2, Monitor } from 'lucide-react';

// Build the iframe document. The agent now returns a single-file React prototype (an `App` component);
// we render it via an in-browser transpiler — React 18 + Babel-standalone + Tailwind loaded in the
// iframe, which mounts <App/> and surfaces transpile/runtime errors instead of a blank frame. A older
// full-HTML preview (starts with <!doctype/<html) is rendered as-is (back-compat).
function buildSrcDoc(code: string): string {
  if (/^\s*(<!doctype|<html)/i.test(code)) return code;
  const safe = code
    // The harness provides React globals + mounts <App/>; strip contract violations that would break
    // the Babel parse (module syntax) or double-mount.
    .replace(/^\s*import\s[^\n]*;?\s*$/gm, '')          // no module imports in-harness
    .replace(/^\s*export\s+default\s+/gm, '')           // `export default App` → `App`
    .replace(/^(\s*)export\s+/gm, '$1')                 // `export const X` → `const X`
    .replace(/<\/script>/gi, '<\\/script>');            // don't let a string break the tag
  return `<!doctype html><html><head><meta charset="utf-8"/>
<script crossorigin src="https://unpkg.com/react@18/umd/react.production.min.js"></script>
<script crossorigin src="https://unpkg.com/react-dom@18/umd/react-dom.production.min.js"></script>
<script src="https://unpkg.com/@babel/standalone@7/babel.min.js"></script>
<script src="https://cdn.tailwindcss.com"></script>
<style>html,body{margin:0;height:100%}body{font-family:system-ui,-apple-system,sans-serif}#err{white-space:pre-wrap;color:#b91c1c;padding:16px;font:12px/1.5 ui-monospace,monospace}</style>
</head><body>
<div id="root"></div>
<script>window.addEventListener('error',function(e){var r=document.getElementById('root');if(r&&!r.dataset.mounted){r.innerHTML='<pre id="err">Preview error: '+(e.message||e.error||e)+'</pre>';}});</script>
<script type="text/babel" data-presets="react">
const { useState, useEffect, useMemo, useRef, useCallback, useReducer } = React;
try {
${safe}
  const _r = ReactDOM.createRoot(document.getElementById('root'));
  _r.render(React.createElement(App));
  document.getElementById('root').dataset.mounted = '1';
} catch (err) {
  document.getElementById('root').innerHTML = '<pre id="err">Preview error: ' + (err && err.stack || err) + '</pre>';
}
</script>
</body></html>`;
}

export function SpecPreviewPane({ docId, refreshSignal }: { docId: string; refreshSignal?: number }) {
  // Which version's prototype to show; null = the latest generated. A new /preview resets to latest.
  const [sel, setSel] = useState<number | null>(null);
  useEffect(() => { setSel(null); }, [refreshSignal, docId]);

  const { data, isLoading } = useApiQuery<{
    html: string | null; revision_number: number | null; versions: number[]; latest_revision_number: number | null;
  }>(
    ['spec-preview', docId, refreshSignal ?? 0, sel ?? 'latest'],
    `/studio/documents/${docId}/preview${sel != null ? `?revision_number=${sel}` : ''}`,
  );

  if (isLoading) {
    return <div className="flex h-full items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  }
  if (!data?.html) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 px-6 text-center text-muted-foreground">
        <Monitor className="h-8 w-8" />
        <p className="font-medium">No prototype yet</p>
        <p className="text-sm">Run <code>/preview</code> in the chat to generate an interactive React prototype of this spec (or <code>/preview v3</code> for a specific version).</p>
      </div>
    );
  }
  return (
    <div className="flex h-full flex-col">
      {/* Header: switch between prototypes generated for different spec versions. */}
      {(data.versions?.length ?? 0) > 1 ? (
        <div className="shrink-0 flex items-center gap-2 border-b px-3 py-1.5 text-[11px] text-muted-foreground">
          <span>Prototype of spec</span>
          <select value={data.revision_number ?? ''} onChange={(e) => setSel(Number(e.target.value))}
            className="h-6 rounded border bg-background px-1 text-[11px]">
            {data.versions.map((v) => (
              <option key={v} value={v}>v{v}{v === data.latest_revision_number ? ' (latest)' : ''}</option>
            ))}
          </select>
        </div>
      ) : typeof data.revision_number === 'number' ? (
        <div className="shrink-0 border-b px-3 py-1.5 text-[11px] text-muted-foreground">
          Prototype of spec v{data.revision_number} · generated from the spec
        </div>
      ) : null}
      {/* Sandboxed with NO allow-same-origin → the LLM-generated React code runs in an opaque origin,
          isolated from the app (can't touch our cookies/storage), while still loading React/Babel. */}
      <iframe
        title="Spec prototype"
        srcDoc={buildSrcDoc(data.html)}
        sandbox="allow-scripts"
        className="min-h-0 flex-1 w-full border-0 bg-white"
      />
    </div>
  );
}
