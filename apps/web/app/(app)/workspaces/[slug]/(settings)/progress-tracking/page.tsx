'use client';

/**
 * Settings › Progress tracking — where this workspace forwards its agent journal (agent work journal,
 * part F). Atlas keeps the journal; each enabled sink gets a copy of the events it's subscribed to:
 *   • MCP sink   — Atlas calls a tool (default `record_progress`) on your progress tracker's MCP server
 *   • Webhook    — a signed JSON POST (X-Atlas-Signature: sha256 HMAC of the body)
 * No sinks = everything stays in Atlas. Owner/admin only (the API enforces it); tokens are write-only.
 */

import { useState } from 'react';
import { useParams } from 'next/navigation';
import { toast } from 'sonner';
import { Activity, Plus, Trash2, Loader2, PlugZap } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { apiFetch, useApi } from '@/lib/use-api';
import { cn } from '@/lib/utils';

type Sink = {
  id: string; name: string; kind: 'mcp' | 'webhook'; enabled: boolean; endpoint_url: string;
  auth: { type: string; header_name?: string | null }; events: string[]; tool_name?: string | null;
  arg_map?: Record<string, string | null> | null; last_delivery_at?: string | null; last_error?: string | null;
};
type SinkList = { sinks: Sink[]; available_events: string[] };

const EVENT_LABEL: Record<string, string> = {
  progress: 'Progress updates', plan_updated: 'Plan changes', plan_step_updated: 'Plan step status',
  status_changed: 'Status changes', question: 'Questions', answer: 'Answers', question_resolved: 'Questions resolved', subtasks_created: 'Subtasks created',
};

export default function ProgressTrackingPage() {
  const { slug } = useParams<{ slug: string }>();
  const { data, refetch, error } = useApi<SinkList>(`/workspaces/${slug}/progress-sinks`);
  const events = data?.available_events ?? Object.keys(EVENT_LABEL);

  const [name, setName] = useState('Progress tracker');
  const [kind, setKind] = useState<'mcp' | 'webhook'>('mcp');
  const [url, setUrl] = useState('');
  const [token, setToken] = useState('');
  const [tool, setTool] = useState('record_progress');
  const [argMap, setArgMap] = useState('');
  const [picked, setPicked] = useState<string[]>(Object.keys(EVENT_LABEL));
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState<string | null>(null);

  const add = async () => {
    let parsedMap: Record<string, string | null> | null = null;
    if (argMap.trim()) {
      try { parsedMap = JSON.parse(argMap); } catch { toast.error('Field renames must be JSON, e.g. {"summary": "note"}'); return; }
    }
    setSaving(true);
    try {
      await apiFetch(`/workspaces/${slug}/progress-sinks`, {
        method: 'POST',
        body: JSON.stringify({
          name: name.trim(), kind, endpoint_url: url.trim(), events: picked,
          auth: token.trim() ? { type: 'bearer', token: token.trim() } : { type: 'none' },
          tool_name: kind === 'mcp' ? (tool.trim() || 'record_progress') : null, arg_map: parsedMap,
        }),
      });
      toast.success(`Added ${name.trim()}`);
      setUrl(''); setToken(''); setArgMap('');
      refetch();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'Could not add the sink'); }
    finally { setSaving(false); }
  };

  const patch = async (s: Sink, body: Record<string, unknown>, ok: string) => {
    try { await apiFetch(`/workspaces/${slug}/progress-sinks/${s.id}`, { method: 'PATCH', body: JSON.stringify(body) }); toast.success(ok); refetch(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Could not update the sink'); }
  };
  const remove = async (s: Sink) => {
    if (!confirm(`Remove ${s.name}? Atlas will stop sending it events.`)) return;
    try { await apiFetch(`/workspaces/${slug}/progress-sinks/${s.id}`, { method: 'DELETE' }); refetch(); }
    catch (e) { toast.error(e instanceof Error ? e.message : 'Could not remove the sink'); }
  };
  const test = async (s: Sink) => {
    setTesting(s.id);
    try {
      const r = await apiFetch<{ ok: boolean; error?: string }>(`/workspaces/${slug}/progress-sinks/${s.id}/test`, { method: 'POST' });
      if (r.ok) toast.success(`${s.name} received the test event`); else toast.error(r.error || 'The test event failed');
      refetch();
    } catch (e) { toast.error(e instanceof Error ? e.message : 'The test event failed'); }
    finally { setTesting(null); }
  };

  return (
    <div className="space-y-8">
      <section className="space-y-2">
        <h2 className="flex items-center gap-1.5 text-[15px] font-semibold"><Activity className="h-4 w-4" /> Progress tracking</h2>
        <p className="text-[13px] text-muted-foreground">
          Agents keep a journal on each issue — their plan, progress updates, questions and subtasks. Atlas keeps it, and
          can send a copy of each event to your progress tracker. Add its MCP server (Atlas calls one of its tools for each
          event) or a webhook. With nothing added, progress stays in Atlas only.
        </p>
        {error && <p className="text-[13px] text-red-600">Only the workspace owner or an admin can manage progress tracking.</p>}
      </section>

      {(data?.sinks ?? []).length > 0 && (
        <section className="divide-y rounded-lg border">
          {data!.sinks.map((s) => (
            <div key={s.id} className="space-y-2 px-4 py-3">
              <div className="flex items-center gap-2">
                <span className={cn('h-2 w-2 rounded-full', !s.enabled ? 'bg-muted-foreground/40' : s.last_error ? 'bg-red-500' : 'bg-emerald-500')} />
                <span className="text-sm font-medium">{s.name}</span>
                <span className="rounded bg-muted px-1.5 py-0.5 text-[11px] uppercase text-muted-foreground">{s.kind}</span>
                {s.kind === 'mcp' && <code className="text-[11.5px] text-muted-foreground">{s.tool_name}</code>}
                <div className="ml-auto flex items-center gap-1.5">
                  <Button size="sm" variant="outline" className="h-7 gap-1" disabled={testing === s.id} onClick={() => void test(s)}>
                    {testing === s.id ? <Loader2 className="h-3 w-3 animate-spin" /> : <PlugZap className="h-3 w-3" />} Test
                  </Button>
                  <Button size="sm" variant="outline" className="h-7" onClick={() => void patch(s, { enabled: !s.enabled }, s.enabled ? 'Paused' : 'Resumed')}>
                    {s.enabled ? 'Pause' : 'Resume'}
                  </Button>
                  <Button size="sm" variant="ghost" className="h-7 w-7 p-0" title="Remove" onClick={() => void remove(s)}><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
              </div>
              <div className="truncate text-[12px] text-muted-foreground">{s.endpoint_url} · auth: {s.auth.type}</div>
              <div className="flex flex-wrap gap-1.5">
                {events.map((ev) => {
                  const on = s.events.includes(ev);
                  return (
                    <button key={ev} type="button"
                      onClick={() => void patch(s, { events: on ? s.events.filter((x) => x !== ev) : [...s.events, ev] }, 'Events updated')}
                      className={cn('rounded-full border px-2 py-0.5 text-[11.5px]', on ? 'border-primary/50 bg-primary/10 text-foreground' : 'text-muted-foreground')}>
                      {EVENT_LABEL[ev] ?? ev}
                    </button>
                  );
                })}
              </div>
              <div className="text-[11.5px] text-muted-foreground">
                {s.last_error
                  ? <span className="text-red-600">Last error: {s.last_error}</span>
                  : s.last_delivery_at ? `Last delivered ${new Date(s.last_delivery_at).toLocaleString()}` : 'Nothing sent yet'}
              </div>
            </div>
          ))}
        </section>
      )}

      <section className="space-y-3 rounded-lg border p-4">
        <h3 className="text-[13.5px] font-semibold">Add a destination</h3>
        <div className="grid gap-2 sm:grid-cols-2">
          <Input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" className="h-8" />
          <select value={kind} onChange={(e) => setKind(e.target.value as 'mcp' | 'webhook')} className="h-8 rounded-md border bg-background px-2 text-sm">
            <option value="mcp">MCP server (calls a tool)</option>
            <option value="webhook">Webhook (signed JSON POST)</option>
          </select>
          <Input value={url} onChange={(e) => setUrl(e.target.value)} placeholder={kind === 'mcp' ? 'https://tracker.example.com/mcp' : 'https://tracker.example.com/hooks/atlas'} className="h-8 sm:col-span-2" />
          <Input value={token} onChange={(e) => setToken(e.target.value)} type="password" placeholder={kind === 'mcp' ? 'Bearer token (optional)' : 'Signing secret / bearer token'} className="h-8" />
          {kind === 'mcp' && <Input value={tool} onChange={(e) => setTool(e.target.value)} placeholder="Tool name (record_progress)" className="h-8" />}
          {kind === 'mcp' && (
            <Input value={argMap} onChange={(e) => setArgMap(e.target.value)} placeholder='Rename fields for the tool (optional), e.g. {"summary": "note"}' className="h-8 sm:col-span-2" />
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {events.map((ev) => {
            const on = picked.includes(ev);
            return (
              <button key={ev} type="button" onClick={() => setPicked(on ? picked.filter((x) => x !== ev) : [...picked, ev])}
                className={cn('rounded-full border px-2 py-0.5 text-[11.5px]', on ? 'border-primary/50 bg-primary/10 text-foreground' : 'text-muted-foreground')}>
                {EVENT_LABEL[ev] ?? ev}
              </button>
            );
          })}
        </div>
        <Button size="sm" className="h-8 gap-1" disabled={saving || !url.trim() || !name.trim() || !picked.length} onClick={() => void add()}>
          {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />} Add
        </Button>
      </section>
    </div>
  );
}
