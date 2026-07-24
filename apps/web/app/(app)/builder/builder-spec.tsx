'use client';

// "Spec" tab — renders the active spec's current content (markdown) read-only in the right pane,
// so you can read the drafted spec without leaving the Builder. Live drafting streams in the chat;
// this shows the saved document.

import { useEffect, useState } from 'react';
import Link from 'next/link';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { apiFetch } from '@/lib/use-api';
import { FileText, Loader2, ExternalLink } from 'lucide-react';

interface Doc {
  id: string;
  title: string;
  readiness?: string;
  content_text?: string;
  current_revision?: { content_text?: string } | null;
}

const MD_CLASS =
  'text-sm leading-relaxed break-words ' +
  '[&_h1]:mt-4 [&_h1]:text-lg [&_h1]:font-bold ' +
  '[&_h2]:mt-3 [&_h2]:text-base [&_h2]:font-semibold ' +
  '[&_h3]:mt-2 [&_h3]:font-medium ' +
  '[&_p]:my-2 [&_ul]:my-2 [&_ul]:list-disc [&_ul]:pl-5 [&_ol]:my-2 [&_ol]:list-decimal [&_ol]:pl-5 [&_li]:my-0.5 ' +
  '[&_a]:text-primary [&_a]:underline [&_strong]:font-semibold [&_hr]:my-3 ' +
  '[&_code]:rounded [&_code]:bg-muted [&_code]:px-1 [&_code]:text-[13px] ' +
  '[&_pre]:my-2 [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-muted [&_pre]:p-3 ' +
  '[&_blockquote]:border-l-2 [&_blockquote]:pl-3 [&_blockquote]:text-muted-foreground ' +
  '[&_table]:my-2 [&_table]:w-full [&_th]:border [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_td]:border [&_td]:px-2 [&_td]:py-1';

export function BuilderSpec({ owner, repo, docId }: { owner: string; repo: string; docId?: string }) {
  const [doc, setDoc] = useState<Doc | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!docId) { setDoc(null); return; }
    setLoading(true);
    let cancelled = false;
    apiFetch<Doc>(`/repos/${owner}/${repo}/documents/${docId}`)
      .then((d) => { if (!cancelled) setDoc(d); })
      .catch(() => { if (!cancelled) setDoc(null); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [owner, repo, docId]);

  if (!docId) return <div className="text-sm text-muted-foreground">Generate or pick a spec to read it here.</div>;
  if (loading && !doc) return <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>;
  if (!doc) return <div className="text-sm text-muted-foreground">Couldn&apos;t load the spec.</div>;

  const body = (doc.content_text || doc.current_revision?.content_text || '').trim();

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 border-b pb-2">
        <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
        <span className="min-w-0 flex-1 truncate font-medium">{doc.title || 'Untitled'}</span>
        {doc.readiness && (
          <span className="shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] uppercase text-muted-foreground">{doc.readiness}</span>
        )}
        <Link href={`/${owner}/${repo}/docs/${doc.id}`} className="shrink-0 text-xs text-primary hover:underline">
          <ExternalLink className="mr-0.5 inline h-3 w-3" />Open
        </Link>
      </div>
      {body ? (
        <div className={MD_CLASS}>
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{body}</ReactMarkdown>
        </div>
      ) : (
        <div className="text-sm text-muted-foreground">
          This spec is still empty — it fills in as the writer drafts it (live drafting streams in the chat).
        </div>
      )}
    </div>
  );
}
