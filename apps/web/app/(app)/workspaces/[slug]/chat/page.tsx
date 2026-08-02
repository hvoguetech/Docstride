'use client';

/**
 * Workspace chat (atlas #527, P2) — first-class, listable conversations.
 *
 * Left: "past sessions" for this workspace (resume any). Right: the selected session's
 * transcript + a composer. A session is NOT a spec — it can later be promoted to one
 * ("Turn into spec"). Messages persist via /chat-sessions/{id}/messages and are unified
 * on session_id, so a spec's own thread and a general chat are the same store.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Input } from '@/components/ui/input';
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from '@/components/ui/dialog';
import { MessageSquare, Plus, Loader2, Send, FileText, ArrowUpRight } from 'lucide-react';
import { toast } from 'sonner';

interface DocType { category_slug: string; name: string }

interface SessionRow {
  id: string;
  title: string | null;
  document_id: string | null;
  last_message: string | null;
  message_count: number | null;
  updated_at: string | null;
}
interface Msg {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  author_username: string | null;
  created_at: string | null;
}

function relTime(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso).getTime();
  const s = Math.floor((Date.now() - d) / 1000);
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

export default function WorkspaceChatPage() {
  const params = useParams<{ slug: string }>();
  const slug = params.slug;

  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [loadingSessions, setLoadingSessions] = useState(true);
  const [loadingMsgs, setLoadingMsgs] = useState(false);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [types, setTypes] = useState<DocType[]>([]);
  const [promoteOpen, setPromoteOpen] = useState(false);
  const [promoteType, setPromoteType] = useState('');
  const [promoteTitle, setPromoteTitle] = useState('');
  const [promoting, setPromoting] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const router = useRouter();

  const loadSessions = useCallback(async () => {
    setLoadingSessions(true);
    try {
      const r = await apiFetch<{ sessions: SessionRow[] }>(`/workspaces/${slug}/chat-sessions`);
      setSessions(r.sessions ?? []);
      setSelected((cur) => cur ?? r.sessions?.[0]?.id ?? null);
    } catch { setSessions([]); } finally { setLoadingSessions(false); }
  }, [slug]);
  useEffect(() => { loadSessions(); }, [loadSessions]);

  const loadMessages = useCallback(async (id: string) => {
    setLoadingMsgs(true);
    try {
      const r = await apiFetch<{ messages: Msg[] }>(`/chat-sessions/${id}/messages`);
      setMessages(r.messages ?? []);
    } catch { setMessages([]); } finally { setLoadingMsgs(false); }
  }, []);
  useEffect(() => { if (selected) loadMessages(selected); else setMessages([]); }, [selected, loadMessages]);
  useEffect(() => { scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight }); }, [messages]);

  const newChat = async () => {
    try {
      const s = await apiFetch<SessionRow>(`/workspaces/${slug}/chat-sessions`, {
        method: 'POST', body: JSON.stringify({}),
      });
      setSessions((cur) => [{ ...s, message_count: 0, last_message: null }, ...cur]);
      setSelected(s.id);
      setMessages([]);
    } catch { toast.error('Could not start a new chat.'); }
  };

  // Document types for the "Turn into spec" picker.
  useEffect(() => {
    apiFetch<DocType[]>(`/workspaces/${slug}/document-templates`)
      .then((r) => setTypes(r ?? []))
      .catch(() => setTypes([]));
  }, [slug]);

  const send = async () => {
    const content = draft.trim();
    if (!content || !selected || sending) return;
    setSending(true);
    setDraft('');
    const sid = selected;
    try {
      const m = await apiFetch<Msg>(`/chat-sessions/${sid}/messages`, {
        method: 'POST', body: JSON.stringify({ role: 'user', content }),
      });
      setMessages((cur) => [...cur, m]);
      // Let the assistant reply so a general chat actually converses.
      setThinking(true);
      try {
        const a = await apiFetch<Msg>(`/chat-sessions/${sid}/assistant`, { method: 'POST', body: '{}' });
        if (sid === selected) setMessages((cur) => [...cur, a]);
      } catch { /* assistant is best-effort; the user turn is saved regardless */ }
      finally { setThinking(false); }
      loadSessions();  // refresh title/preview/order
    } catch {
      toast.error('Message failed to send.');
      setDraft(content);
    } finally { setSending(false); }
  };

  const promote = async () => {
    if (!selected || promoting) return;
    setPromoting(true);
    try {
      const r = await apiFetch<{ document_id: string }>(`/chat-sessions/${selected}/promote`, {
        method: 'POST',
        body: JSON.stringify({ category_slug: promoteType || null, title: promoteTitle.trim() || null }),
      });
      setPromoteOpen(false);
      toast.success('Spec created from this chat.');
      router.push(`/workspaces/${slug}/docs/${r.document_id}`);
    } catch {
      toast.error('Could not turn this chat into a spec.');
    } finally { setPromoting(false); }
  };

  const selectedSession = sessions.find((s) => s.id === selected) || null;

  return (
    <div className="flex h-[calc(100vh-3.5rem)]">
      {/* Sessions rail */}
      <aside className="flex w-72 shrink-0 flex-col border-r border-border">
        <div className="flex items-center justify-between px-3 py-3">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold">
            <MessageSquare className="h-4 w-4 text-indigo-500" /> Chats
          </h2>
          <Button size="sm" className="h-7 gap-1 text-xs" onClick={newChat}>
            <Plus className="h-3.5 w-3.5" /> New
          </Button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
          {loadingSessions ? (
            <div className="flex justify-center py-6"><Loader2 className="h-4 w-4 animate-spin text-muted-foreground" /></div>
          ) : sessions.length === 0 ? (
            <p className="px-2 py-6 text-center text-xs text-muted-foreground">
              No chats yet. Start one — you can turn it into a spec later.
            </p>
          ) : (
            <ul className="space-y-0.5">
              {sessions.map((s) => (
                <li key={s.id}>
                  <button
                    type="button"
                    onClick={() => setSelected(s.id)}
                    className={`w-full rounded-md px-2 py-2 text-left transition-colors ${
                      selected === s.id ? 'bg-accent' : 'hover:bg-muted/60'
                    }`}
                  >
                    <div className="flex items-center gap-1.5">
                      <span className="min-w-0 flex-1 truncate text-sm font-medium">
                        {s.title || 'Untitled chat'}
                      </span>
                      {s.document_id && <FileText className="h-3 w-3 shrink-0 text-indigo-500" />}
                      <span className="shrink-0 text-[10px] text-muted-foreground">{relTime(s.updated_at)}</span>
                    </div>
                    {s.last_message && (
                      <p className="mt-0.5 truncate text-xs text-muted-foreground">{s.last_message}</p>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </aside>

      {/* Conversation */}
      <section className="flex min-w-0 flex-1 flex-col">
        {!selected ? (
          <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
            Select a chat, or start a new one.
          </div>
        ) : (
          <>
            <header className="flex items-center justify-between border-b border-border px-4 py-3">
              <div className="min-w-0">
                <h3 className="truncate text-sm font-semibold">{selectedSession?.title || 'Untitled chat'}</h3>
                <p className="text-xs text-muted-foreground">
                  {selectedSession?.document_id ? 'Linked to a spec' : 'Not a spec yet'}
                </p>
              </div>
              {selectedSession?.document_id ? (
                <Button asChild variant="outline" size="sm" className="h-7 gap-1 text-xs">
                  <Link href={`/workspaces/${slug}/docs/${selectedSession.document_id}`}>
                    <FileText className="h-3.5 w-3.5" /> Open spec
                  </Link>
                </Button>
              ) : (
                <Button variant="outline" size="sm" className="h-7 gap-1 text-xs"
                  onClick={() => { setPromoteTitle(selectedSession?.title || ''); setPromoteOpen(true); }}>
                  <ArrowUpRight className="h-3.5 w-3.5" /> Turn into spec
                </Button>
              )}
            </header>

            <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 py-4">
              {loadingMsgs ? (
                <div className="flex justify-center py-8"><Loader2 className="h-5 w-5 animate-spin text-muted-foreground" /></div>
              ) : messages.length === 0 ? (
                <p className="py-8 text-center text-sm text-muted-foreground">No messages yet — say something.</p>
              ) : (
                messages.map((m) => (
                  <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                    <div
                      className={`max-w-[75%] rounded-2xl px-3 py-2 text-sm ${
                        m.role === 'user'
                          ? 'bg-indigo-600 text-white'
                          : m.role === 'system'
                            ? 'bg-muted text-muted-foreground italic'
                            : 'bg-muted'
                      }`}
                    >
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
          </>
        )}
      </section>

      {/* Turn into spec — blank Document of a chosen type; the transcript attaches as context. */}
      <Dialog open={promoteOpen} onOpenChange={setPromoteOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Turn this chat into a spec</DialogTitle>
            <DialogDescription>
              Creates a blank spec of the chosen type and attaches this conversation to it. No AI
              synthesis — the chat becomes the spec&apos;s context; you author the sections.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Title</label>
              <Input value={promoteTitle} onChange={(e) => setPromoteTitle(e.target.value)}
                placeholder="Spec title" />
            </div>
            <div className="space-y-1">
              <label className="text-xs font-medium text-muted-foreground">Type</label>
              <select
                value={promoteType}
                onChange={(e) => setPromoteType(e.target.value)}
                className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
              >
                <option value="">No type (blank)</option>
                {types.map((t) => (
                  <option key={t.category_slug} value={t.category_slug}>{t.name}</option>
                ))}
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
