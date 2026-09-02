'use client';

/**
 * Records-management panel (DMS governance) — Legal Hold + Retention + routed Sign-off.
 *
 * Legal hold: while on, the document can't be hard-deleted (nor expire). Retention: a "keep until"
 * date; deletion before it is blocked. Sign-off: route the doc to human approvers who each formally
 * approve/reject; once all approve the doc is approved-of-record (locked + attested). Backed by
 * POST …/legal-hold, POST …/retention, and POST …/signoff/{request,decision,cancel} (+ GET …/signoffs).
 */

import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { ShieldAlert, ShieldCheck, CalendarClock, Loader2, Stamp, X, Check, Ban, BookOpen } from 'lucide-react';
import { MemberCombobox } from '@/app/(app)/documents/member-combobox';
import { ApprovalRunPanel } from './approval-run-panel';
import { toast } from 'sonner';

interface Gov { legal_hold: boolean; legal_hold_reason?: string | null; retention_until?: string | null; workspace_slug?: string | null }
interface SignoffRow { id: string; approver_username?: string | null; status: string; note?: string | null; decided_at?: string | null }

const badgeCls = (s: string) =>
  s === 'approved' ? 'bg-green-100 text-green-700 dark:bg-green-950/50 dark:text-green-300'
    : s === 'rejected' ? 'bg-red-100 text-red-700 dark:bg-red-950/50 dark:text-red-300'
      : 'bg-amber-100 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300';

export function DocumentGovernancePanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [g, setG] = useState<Gov | null>(null);
  const [reason, setReason] = useState('');
  const [retDate, setRetDate] = useState('');   // YYYY-MM-DD
  const [busy, setBusy] = useState<string | null>(null);
  const [wsSlug, setWsSlug] = useState<string | null>(null);
  const [signoffStatus, setSignoffStatus] = useState<string | null>(null);
  const [signoffs, setSignoffs] = useState<SignoffRow[]>([]);
  const [approverInput, setApproverInput] = useState('');
  const [approvers, setApprovers] = useState<string[]>([]);

  const load = useCallback(async () => {
    try {
      const d = await apiFetch<Gov>(base);
      setG({ legal_hold: !!d.legal_hold, legal_hold_reason: d.legal_hold_reason, retention_until: d.retention_until });
      setReason(d.legal_hold_reason || '');
      setRetDate(d.retention_until ? String(d.retention_until).slice(0, 10) : '');
      setWsSlug(d.workspace_slug || null);
    } catch { setG(null); return; }
    try {
      const s = await apiFetch<{ signoff_status: string | null; signoffs: SignoffRow[] }>(`${base}/signoffs`);
      setSignoffStatus(s.signoff_status);
      setSignoffs(s.signoffs || []);
    } catch { /* sign-off is optional context */ }
  }, [base]);
  useEffect(() => { load(); }, [load]);

  // Check the doc against the authored glossary (atlas #688) — files conflicts as open questions.
  const checkGlossary = async () => {
    setBusy('glossary');
    try {
      const r = await apiFetch<{ findings: any[]; filed: number }>(`${base}/glossary-check`, { method: 'POST' });
      const n = r.findings?.length ?? 0;
      toast.success(n === 0 ? 'No glossary conflicts found.'
        : `Found ${n} glossary issue${n === 1 ? '' : 's'}${r.filed ? ` — filed ${r.filed} open question${r.filed === 1 ? '' : 's'}` : ''}.`);
    } catch (e: any) { toast.error(e?.message || 'Glossary check failed'); }
    finally { setBusy(null); }
  };

  // Propose glossary definitions for novel terms this doc introduces (atlas #689).
  const proposeTerms = async () => {
    setBusy('propose');
    try {
      const r = await apiFetch<{ proposed: any[]; count: number }>(`${base}/glossary-propose-terms`, { method: 'POST' });
      toast.success(r.count === 0 ? 'No new glossary terms found.'
        : `Proposed ${r.count} new term${r.count === 1 ? '' : 's'} — verify them in the Glossary.`);
    } catch (e: any) { toast.error(e?.message || 'Could not propose terms'); }
    finally { setBusy(null); }
  };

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

  const addApprover = () => {
    const v = approverInput.trim();
    if (v && !approvers.includes(v)) setApprovers([...approvers, v]);
    setApproverInput('');
  };
  const requestSignoff = async () => {
    const pending = approverInput.trim();
    const list = pending && !approvers.includes(pending) ? [...approvers, pending] : approvers;
    if (!list.length) { toast.error('Add at least one approver'); return; }
    setBusy('signoff');
    try {
      await apiFetch(`${base}/signoff/request`, { method: 'POST', body: JSON.stringify({ approver_usernames: list }) });
      toast.success('Sign-off requested'); setApprovers([]); setApproverInput(''); load();
    } catch (e: any) { toast.error(e?.message || 'Could not request sign-off'); }
    finally { setBusy(null); }
  };
  const decide = async (decision: 'approved' | 'rejected') => {
    setBusy('decide');
    try {
      await apiFetch(`${base}/signoff/decision`, { method: 'POST', body: JSON.stringify({ decision }) });
      toast.success(decision === 'approved' ? 'Signed off' : 'Sign-off rejected'); load();
    } catch (e: any) { toast.error(e?.message || 'You are not a routed approver'); }
    finally { setBusy(null); }
  };
  const cancelSignoff = async () => {
    setBusy('signoff');
    try {
      await apiFetch(`${base}/signoff/cancel`, { method: 'POST' }); toast.success('Routing cleared'); load();
    } catch (e: any) { toast.error(e?.message || 'Could not cancel'); }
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

        {/* Sign-off */}
        <div className="space-y-1.5 border-t pt-2">
          <div className="flex items-center gap-2">
            <Stamp className="h-3.5 w-3.5 text-muted-foreground" />
            <span className="text-xs font-medium text-muted-foreground">Sign-off</span>
            {signoffStatus && (
              <span className={`ml-auto rounded-full px-1.5 py-0.5 text-[10px] font-medium ${badgeCls(signoffStatus)}`}>{signoffStatus}</span>
            )}
          </div>

          {signoffs.length > 0 ? (
            <div className="space-y-1">
              {signoffs.map((s) => (
                <div key={s.id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate">{s.approver_username || 'approver'}</span>
                  <span className={`rounded-full px-1.5 py-0.5 text-[10px] font-medium ${badgeCls(s.status)}`}>{s.status}</span>
                </div>
              ))}
              {signoffStatus === 'pending' && (
                <div className="flex items-center gap-2 pt-1">
                  <Button size="sm" variant="outline" className="h-7 text-xs" disabled={busy !== null} onClick={() => decide('approved')}>
                    {busy === 'decide' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <><Check className="mr-1 h-3.5 w-3.5" />Approve</>}
                  </Button>
                  <Button size="sm" variant="ghost" className="h-7 text-xs text-red-600" disabled={busy !== null} onClick={() => decide('rejected')}>
                    <Ban className="mr-1 h-3.5 w-3.5" />Reject
                  </Button>
                  <Button size="sm" variant="ghost" className="ml-auto h-7 text-xs" disabled={busy !== null} onClick={cancelSignoff}>Cancel</Button>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-1.5">
              {approvers.length > 0 && (
                <div className="flex flex-wrap gap-1">
                  {approvers.map((u) => (
                    <span key={u} className="inline-flex items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-[11px]">
                      {u}
                      <button type="button" onClick={() => setApprovers(approvers.filter((x) => x !== u))}><X className="h-3 w-3" /></button>
                    </span>
                  ))}
                </div>
              )}
              <div className="flex items-center gap-2">
                {wsSlug ? (
                  <div className="flex-1">
                    <MemberCombobox slug={wsSlug} value={approverInput} onChange={setApproverInput} onEnter={addApprover} placeholder="approver username/email" />
                  </div>
                ) : (
                  <Input value={approverInput} onChange={(e) => setApproverInput(e.target.value)} placeholder="approver username" className="h-7 flex-1 text-xs" />
                )}
                <Button size="sm" variant="ghost" className="h-7 text-xs" disabled={!approverInput.trim()} onClick={addApprover}>Add</Button>
              </div>
              <Button size="sm" variant="outline" className="h-7 w-full text-xs"
                disabled={busy !== null || (!approvers.length && !approverInput.trim())} onClick={requestSignoff}>
                {busy === 'signoff' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : 'Request sign-off'}
              </Button>
            </div>
          )}
        </div>

        {/* Glossary check + authoring loop (atlas #688/#689). */}
        <div className="space-y-2 rounded-lg border p-3">
          <div className="flex items-center justify-between gap-2">
            <div>
              <p className="text-sm font-medium">Glossary check</p>
              <p className="text-xs text-muted-foreground">Flag terms used against a definition, or coined synonyms of a canonical term.</p>
            </div>
            <Button size="sm" variant="outline" className="gap-1.5" onClick={checkGlossary} disabled={busy === 'glossary'}>
              {busy === 'glossary' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BookOpen className="h-3.5 w-3.5" />} Check
            </Button>
          </div>
          <div className="flex items-center justify-between gap-2 border-t pt-2">
            <div>
              <p className="text-sm font-medium">Suggest glossary terms</p>
              <p className="text-xs text-muted-foreground">Draft definitions for domain terms this doc introduces — verify them in the Glossary.</p>
            </div>
            <Button size="sm" variant="outline" className="gap-1.5" onClick={proposeTerms} disabled={busy === 'propose'}>
              {busy === 'propose' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <BookOpen className="h-3.5 w-3.5" />} Suggest
            </Button>
          </div>
        </div>

        {/* Approval workflow runs (atlas #679) — staged LLM gates → advance or ask. */}
        {wsSlug && <ApprovalRunPanel slug={wsSlug} docId={docId} />}
      </CardContent>
    </Card>
  );
}
