'use client';

import { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Loader2, RefreshCw, ListChecks, CheckCircle2, AlertTriangle, Circle } from 'lucide-react';
import { toast } from 'sonner';

interface StructureElement {
  key: string;
  title: string;
  hint: string;
  status: 'present' | 'weak' | 'missing' | null;
  rationale?: string | null;
  suggestion?: string | null;
}
interface EarsFinding {
  index: number;
  text: string;
  shape: string | null;
  ok: boolean;
  message: string;
}
interface StructureReport {
  document_id: string;
  category_slug: string;
  present: number;
  total: number;
  analyzed: boolean;
  elements: StructureElement[];
  ears?: { checked: number; violations: number; findings: EarsFinding[] };
  rules?: { violations: number; findings: { path: string; title: string; rule: string; message: string }[] };
}

function StatusIcon({ status }: { status: StructureElement['status'] }) {
  if (status === 'present') return <CheckCircle2 className="h-3.5 w-3.5 text-green-600 shrink-0" />;
  if (status === 'weak') return <AlertTriangle className="h-3.5 w-3.5 text-amber-500 shrink-0" />;
  if (status === 'missing') return <Circle className="h-3.5 w-3.5 text-red-500 shrink-0" />;
  return <Circle className="h-3.5 w-3.5 text-muted-foreground/40 shrink-0" />;
}

/**
 * Advisory spec-structure panel: checks the spec against the REQUIRED STRUCTURE for its
 * type (e.g. a backend-dev spec must have Goal, API contract, Permissions, Error handling,
 * Tests, …). Each missing/weak element carries a concrete suggestion. Never gates.
 */
export function SpecStructurePanel({ owner, repo, docId }: { owner: string; repo: string; docId: string }) {
  const base = `/repos/${owner}/${repo}/documents/${docId}`;
  const [report, setReport] = useState<StructureReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try { setReport(await apiFetch<StructureReport>(`${base}/structure`)); }
    catch (e) { console.error('Failed to load structure', e); }
    finally { setLoading(false); }
  }, [base]);

  useEffect(() => { load(); }, [load]);

  const run = async () => {
    setRunning(true);
    try {
      const r = await apiFetch<StructureReport>(`${base}/structure-check`, { method: 'POST' });
      setReport(r);
      if (!r.analyzed) toast.info('Structure check is disabled (no LLM key configured).');
    } catch (e: any) {
      toast.error(e?.message || 'Failed to run structure check');
    } finally { setRunning(false); }
  };

  const elements = report?.elements ?? [];
  const pct = report && report.total ? Math.round((report.present / report.total) * 100) : 0;
  const barColor = pct >= 80 ? '#10B981' : pct >= 50 ? '#F59E0B' : '#EF4444';

  return (
    <div className="rounded-lg border border-border p-4 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <ListChecks className="h-4 w-4 text-muted-foreground" />
          <span className="text-sm font-medium">Spec Structure</span>
          <Badge variant="outline" className="text-[10px]">advisory</Badge>
          {report && (
            <Badge variant="outline" className="text-[11px]" style={{ borderColor: barColor, color: barColor }}>
              {report.present}/{report.total}
            </Badge>
          )}
        </div>
        <Button variant="outline" size="sm" className="h-7 text-[11px]" disabled={running} onClick={run}>
          {running ? <Loader2 className="mr-1 h-3 w-3 animate-spin" /> : <RefreshCw className="mr-1 h-3 w-3" />}
          {report?.analyzed ? 'Re-check' : 'Check'}
        </Button>
      </div>

      {report?.category_slug && (
        <p className="text-[10px] text-muted-foreground/70">Type: <code>{report.category_slug}</code> · required structure</p>
      )}

      {loading ? (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading…
        </div>
      ) : (
        <ul className="space-y-1.5">
          {elements.map((e) => (
            <li key={e.key} className="space-y-0.5">
              <div className="flex items-center gap-1.5">
                <StatusIcon status={e.status} />
                <span className={`text-xs ${e.status === 'missing' ? 'text-muted-foreground' : ''}`}>{e.title}</span>
              </div>
              {(e.status === 'missing' || e.status === 'weak') && e.suggestion && (
                <p className="text-[10px] text-muted-foreground pl-5">{e.suggestion}</p>
              )}
            </li>
          ))}
        </ul>
      )}

      {report?.ears && report.ears.checked > 0 && (
        <div className="space-y-1.5 border-t border-border pt-2">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-medium">EARS syntax</span>
            <Badge
              variant="outline"
              className="text-[10px]"
              style={report.ears.violations
                ? { borderColor: '#F59E0B', color: '#F59E0B' }
                : { borderColor: '#10B981', color: '#10B981' }}
            >
              {report.ears.violations ? `${report.ears.violations} to fix` : 'all valid'}
            </Badge>
          </div>
          <ul className="space-y-1">
            {report.ears.findings.map((f) => (
              <li key={f.index} className="space-y-0.5">
                <div className="flex items-start gap-1.5">
                  {f.ok
                    ? <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-green-600" />
                    : <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />}
                  <span className={`text-[11px] ${f.ok ? '' : 'text-muted-foreground'}`}>{f.text}</span>
                </div>
                {!f.ok && f.message && (
                  <p className="pl-5 text-[10px] text-muted-foreground">{f.message}</p>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {report?.rules && report.rules.findings.length > 0 && (
        <div className="space-y-1.5 border-t border-border pt-2">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-medium">Structure rules</span>
            <Badge variant="outline" className="text-[10px]" style={{ borderColor: '#F59E0B', color: '#F59E0B' }}>
              {report.rules.violations} to fix
            </Badge>
          </div>
          <ul className="space-y-1">
            {report.rules.findings.map((f, i) => (
              <li key={i} className="flex items-start gap-1.5">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                <span className="text-[11px] text-muted-foreground">
                  <span className="font-medium text-foreground">{f.path}</span> — {f.message}
                  <code className="ml-1 text-[10px]">({f.rule})</code>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {report && !report.analyzed && (
        <p className="text-[10px] text-muted-foreground/70">
          Not checked yet — runs in the background on edit, or click Check.
        </p>
      )}
    </div>
  );
}
