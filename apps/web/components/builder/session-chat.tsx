'use client';

/**
 * SessionChat (atlas #527) — a workspace chat session as an embeddable pane, used INSIDE the
 * Builder (not a separate tab). Persists turns to /chat-sessions/{id}/messages, gets an
 * assistant reply after each user turn, and can promote the session into a blank spec of a
 * chosen type ("Turn into spec"). The session LIST lives in the Builder's switcher; this
 * component owns one conversation.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { Loader2, Send, ArrowUpRight } from 'lucide-react';
import { toast } from 'sonner';
import { ComposerPlusMenu } from './composer-plus-menu';

interface Msg {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  created_at: string | null;
}
interface DocType { category_slug: string; name: string }

export function SessionChat({
  slug, sessionId, sessionTitle, onPromoted, onImportRepo,
}: {
  slug: string;
  sessionId: string;
  sessionTitle?: string | null;
  onPromoted?: (documentId: string) => void;
  onImportRepo?: () => void;
}) {
  const [messages, setMessages] = useState<Msg[]>([]);
  const [loading, setLoading] = useState(true);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [types, setTypes] = useState<DocType[]>([]);
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [promoteType, setPromoteType] = useState('');
  const [promoteTitle, setPromoteTitle] = useState('');
  const [promoting, setPromoting] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const r = await apiFetch<{ messages: Msg[] }>(`/chat-sessions/${sessionId}/messages`);
      setMessages(r.messages ?? []);
    } catch { setMessages([]); } finally { setLoading(false); }
  }, [sessionId]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    apiFetch<DocType[]>(`/workspaces/${slug}/document-templates`).then((r) => setTypes(r ?? [])).catch(() => {});
  }, [slug]);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages, thinking]);

  const send = async () => {
    const content = draft.trim();
    if (!content || sending) return;
    setSending(true);
    setDraft('');
    try {
      const m = await apiFetch<Msg>(`/chat-sessions/${sessionId}/messages`, {
        method: 'POST', body: JSON.stringify({ role: 'user', content }),
      });
      setMessages((cur) => [...cur, m]);
      setThinking(true);
      try {
        const a = await apiFetch<Msg>(`/chat-sessions/${sessionId}/assistant`, { method: 'POST', body: '{}' });
        setMessages((cur) => [...cur, a]);
      } catch { /* assistant is best-effort */ } finally { setThinking(false); }
    } catch {
      toast.error('Message failed to send.');
      setDraft(content);
    } finally { setSending(false); }
  };

  // Append a reference/skill line from the "+" menu into the composer (parity with the spec composer).
  const insertIntoDraft = (text: string) =>
    setDraft((d) => (d.trim() ? d.replace(/\s*$/, '') + '\n\n' : '') + text + ' ');

  const promote = async () => {
    if (promoting) return;
    setPromoting(true);
    try {
      const r = await apiFetch<{ document_id: string }>(`/chat-sessions/${sessionId}/promote`, {
        method: 'POST',
        body: JSON.stringify({ category_slug: promoteType || null, title: promoteTitle.trim() || null }),
      });
      setPromoteOpen(false);
      toast.success('Spec created from this chat.');
      onPromoted?.(r.document_id);
    } catch {
      toast.error('Could not turn this chat into a spec.');
    } finally { setPromoting(false); }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex items-center justify-between border-b border-border px-4 py-2.5">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold">{sessionTitle || 'New chat'}</h3>
          <p className="text-xs text-muted-foreground">Not a spec yet — chat, then turn it into one</p>
        </div>
        <Button variant="outline" size="sm" className="h-7 gap-1 text-xs"
          onClick={() => { setPromoteTitle(sessionTitle || ''); setPromoteOpen(true); }}>
          <ArrowUpRight className="h-3.5 w-3.5" /> Turn into spec
        </Button>
      </header>

      <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4">
        {loading ? (
          <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
        ) : messages.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            Start the conversation. When it&apos;s ready, turn it into a spec.
          </p>
        ) : (
          messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
              <div className={`max-w-[80%] rounded-2xl px-3 py-2 text-sm ${
                m.role === 'user' ? 'bg-[hsl(var(--copper))] text-white'
                  : m.role === 'system' ? 'bg-muted text-muted-foreground italic' : 'bg-muted'
              }`}>
                <div className="whitespace-pre-wrap break-words">{m.content}</div>
              </div>
            </div>
          ))
        )}
        {thinking && (
          <div className="flex justify-start">
            <div className="flex items-center gap-1.5 rounded-2xl bg-muted px-3 py-2 text-sm text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> thinking…
            </div>
          </div>
        )}
      </div>

      <div className="border-t border-border p-3">
        <div className="flex items-end gap-2">
          <ComposerPlusMenu workspaceSlug={slug} onInsert={insertIntoDraft}
                            onImportRepo={onImportRepo} disabled={sending} />
          <Textarea
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } }}
            placeholder="Message…  (Enter to send, Shift+Enter for newline)"
            className="min-h-[44px] max-h-40 flex-1 resize-none"
          />
          <Button className="h-11 gap-1" disabled={sending || !draft.trim()} onClick={send}>
            {sending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          </Button>
        </div>
      </div>

      <Dialog open={promoteOpen} onOpenChange={setPromoteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Turn this chat into a spec</DialogTitle>
            <DialogDescription>
              Creates a blank spec of the chosen type and attaches this conversation to it. You author
              the sections; the chat is the context.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Title</label>
              <Input value={promoteTitle} onChange={(e) => setPromoteTitle(e.target.value)} placeholder="Spec title" />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Type</label>
              <select value={promoteType} onChange={(e) => setPromoteType(e.target.value)}
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm">
                <option value="">No type (blank)</option>
                {types.map((t) => <option key={t.category_slug} value={t.category_slug}>{t.name}</option>)}
              </select>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setPromoteOpen(false)} disabled={promoting}>Cancel</Button>
            <Button onClick={promote} disabled={promoting} className="gap-1">
              {promoting ? <Loader2 className="h-4 w-4 animate-spin" /> : <ArrowUpRight className="h-4 w-4" />}
              Create spec
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
