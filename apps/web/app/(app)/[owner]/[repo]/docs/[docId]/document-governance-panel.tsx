'use client';

/**
 * Records-management panel (DMS governance) — Legal Hold + Retention.
 *
 * Legal hold: while on, the document can't be hard-deleted (nor expire). Retention: a "keep until"
 * date; deletion before it is blocked. Backed by POST …/legal-hold and POST …/retention.
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ShieldAlert, ShieldCheck, CalendarClock, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

interface Gov { legal_hold: boolean; legal_hold_reason?: string | null; retention_until?: string | null }

export function DocumentGovernancePanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [g, setG] = useState<Gov | null>(null);
  const [reason, setReason] = useState('');
  const [retDate, setRetDate] = useState('');   // YYYY-MM-DD
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const d = await apiFetch<Gov>(base);
      setG({ legal_hold: !!d.legal_hold, legal_hold_reason: d.legal_hold_reason, retention_until: d.retention_until });
      setReason(d.legal_hold_reason || '');
      setRetDate(d.retention_until ? String(d.retention_until).slice(0, 10) : '');
    } catch { setG(null); }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  const toggleHold = async () => {
    if (!g) return;
    setBusy('hold');
    try {
      await apiFetch(`${base}/legal-hold`, {
        method: 'POST', body: JSON.stringify({ on: !g.legal_hold, reason: reason.trim() || null }),
      });
      toast.success(!g.legal_hold ? 'Legal hold placed' : 'Legal hold released');
      load();
    } catch (e: any) { toast.error(e?.message || 'Could not update hold'); }
    finally { setBusy(null); }
  };

  const saveRetention = async (clear = false) => {
    setBusy('ret');
    try {
      const iso = clear || !retDate ? null : `${retDate}T00:00:00Z`;
      await apiFetch(`${base}/retention`, { method: 'POST', body: JSON.stringify({ retention_until: iso }) });
      toast.success(iso ? 'Retention set' : 'Retention cleared');
      if (clear) setRetDate('');
      load();
    } catch (e: any) { toast.error(e?.message || 'Could not update retention'); }
    finally { setBusy(null); }
  };

  if (!g) return null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-1.5 text-sm font-semibold">
          <ShieldCheck className="h-4 w-4 text-indigo-500" /> Retention &amp; Legal Hold
          {g.legal_hold && (
            <span className="ml-1 inline-flex items-center gap-1 rounded-full bg-red-100 px-1.5 py-0.5 text-[10px] font-medium text-red-700 dark:bg-red-950/50 dark:text-red-300">
              <ShieldAlert className="h-3 w-3" /> On hold
            </span>
          )}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3 pt-0">
        {/* Legal hold */}
        <div className="space-y-1.5">
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-muted-foreground">Legal hold</span>
            <Button size="sm" variant={g.legal_hold ? 'destructive' : 'outline'} className="h-7 text-xs"
              disabled={busy !== null} onClick={toggleHold}>
              {busy === 'hold' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : g.legal_hold ? 'Release hold' : 'Place hold'}
            </Button>
          </div>
          {!g.legal_hold ? null : (
            g.legal_hold_reason && <p className="text-xs text-muted-foreground">Reason: {g.legal_hold_reason}</p>
          )}
          {!g.legal_hold && (
            <Input value={reason} onChange={(e) => setReason(e.target.value)}
              placeholder="Reason (optional)" className="h-7 text-xs" />
          )}
        </div>

        {/* Retention */}
        <div className="space-y-1.5 border-t pt-2">
          <div className="flex items-center gap-2">
            <CalendarClock className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-xs font-medium text-muted-foreground">Retain until</span>
          </div>
          <div className="flex items-center gap-2">
            <Input type="date" value={retDate} onChange={(e) => setRetDate(e.target.value)} className="h-7 flex-1 text-xs" />
            <Button size="sm" variant="outline" className="h-7 text-xs" disabled={busy !== null || !retDate} onClick={() => saveRetention(false)}>
              {busy === 'ret' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Set'}
            </Button>
            {g.retention_until && (
              <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={busy !== null} onClick={() => saveRetention(true)}>
                Clear
              </Button>
            )}
          </div>
          {g.retention_until && (
            <p className="text-xs text-muted-foreground">
              Cannot be deleted before {String(g.retention_until).slice(0, 10)}.
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
