'use client';

import { useState, useEffect, useCallback } from 'react';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Check, Plus, Trash2, Loader2 } from 'lucide-react';
import { toast } from 'sonner';

type ACStatus = 'not_met' | 'met' | 'waived';

interface AcceptanceCriterion {
  id: string;
  description: string;
  category: string;
  status: ACStatus;
  evidence?: string | null;
  position: number;
  linked_issue_id?: string | null;
}

interface CandidateIssue {
  id: string;
  number: number;
  title: string;
}

const AC_STATUS_CONFIG: Record<ACStatus, { label: string; color: string }> = {
  not_met: { label: 'Not met', color: '#94A3B8' },
  met: { label: 'Met', color: '#10B981' },
  waived: { label: 'Waived', color: '#8B5CF6' },
};

const AC_CATEGORIES = ['functional', 'performance', 'security', 'ux'];

/**
 * Acceptance-criteria sub-panel for a spec section. Wires the existing AC endpoints
 * (GET/POST/PATCH/POST status/DELETE under
 * /repos/{owner}/{repo}/documents/{docId}/sections/{sectionId}/acceptance-criteria).
 * Evidence is required (server + client) to mark an AC met or waived — this is what the
 * spec readiness gate enforces at approval/close.
 */
export function AcceptanceCriteriaPanel({
  owner,
  repo,
  docId,
  sectionId,
  sectionIssueNumber,
  candidateIssues = [],
}: {
  owner: string;
  repo: string;
  docId: string;
  sectionId: string;
  // The section's own linked issue number — the default an AC inherits when not overridden.
  sectionIssueNumber?: number | null;
  // The doc's implementing issues, offered for AC-level attribution.
  candidateIssues?: CandidateIssue[];
}) {
  const base = `/repos/${owner}/${repo}/documents/${docId}/sections/${sectionId}/acceptance-criteria`;
  const [criteria, setCriteria] = useState<AcceptanceCriterion[]>([]);
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [newDesc, setNewDesc] = useState('');
  const [newCategory, setNewCategory] = useState('functional');
  const [evidenceDraft, setEvidenceDraft] = useState<Record<string, string>>({});
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setCriteria(await apiFetch<AcceptanceCriterion[]>(base));
    } catch (e) {
      console.error('Failed to load acceptance criteria', e);
    } finally {
      setLoading(false);
    }
  }, [base]);

  useEffect(() => {
    load();
  }, [load]);

  const addCriterion = async () => {
    const description = newDesc.trim();
    if (!description) return;
    setAdding(true);
    try {
      await apiFetch(base, {
        method: 'POST',
        body: JSON.stringify({ description, category: newCategory, position: criteria.length }),
      });
      setNewDesc('');
      setNewCategory('functional');
      await load();
    } catch (e) {
      console.error('Failed to add acceptance criterion', e);
    } finally {
      setAdding(false);
    }
  };

  const setStatus = async (ac: AcceptanceCriterion, status: ACStatus) => {
    const evidence = (evidenceDraft[ac.id] ?? ac.evidence ?? '').trim();
    if ((status === 'met' || status === 'waived') && !evidence) {
      setEvidenceDraft((d) => ({ ...d, [ac.id]: '' }));
      toast.error('Evidence (PR URL, test log, or CI link) is required to mark an AC met or waived.');
      return;
    }
    setBusyId(ac.id);
    try {
      await apiFetch(`${base}/${ac.id}/status`, {
        method: 'POST',
        body: JSON.stringify({ status, evidence: status === 'not_met' ? null : evidence }),
      });
      await load();
    } catch (e) {
      console.error('Failed to set acceptance criterion status', e);
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (ac: AcceptanceCriterion) => {
    if (!confirm('Delete this acceptance criterion?')) return;
    setBusyId(ac.id);
    try {
      await apiFetch(`${base}/${ac.id}`, { method: 'DELETE' });
      await load();
    } catch (e) {
      console.error('Failed to delete acceptance criterion', e);
    } finally {
      setBusyId(null);
    }
  };

  // Attribute this AC to a specific implementing issue (or clear → inherit the section).
  // Lets one section's ACs map to different issues, so a release scopes at AC granularity.
  const linkIssue = async (ac: AcceptanceCriterion, issueId: string | null) => {
    setBusyId(ac.id);
    try {
      await apiFetch(`${base}/${ac.id}/link-issue`, {
        method: 'POST',
        body: JSON.stringify({ issue_id: issueId }),
      });
      await load();
    } catch (e) {
      console.error('Failed to attribute acceptance criterion to issue', e);
      toast.error('Could not change the implementing issue for this criterion.');
    } finally {
      setBusyId(null);
    }
  };

  const metCount = criteria.filter((c) => c.status === 'met' || c.status === 'waived').length;

  return (
    <div className="space-y-2">
      <span className="text-xs font-medium text-muted-foreground">
        Acceptance Criteria{criteria.length > 0 ? ` (${metCount}/${criteria.length} met)` : ''}
      </span>

      {loading ? (
        <div className="flex items-center gap-1 text-xs text-muted-foreground">
          <Loader2 className="h-3 w-3 animate-spin" /> Loading…
        </div>
      ) : (
        <>
          {criteria.length === 0 && (
            <p className="text-xs italic text-muted-foreground/70">
              No acceptance criteria yet. A section needs at least one AC (met-with-evidence)
              to pass the readiness gate.
            </p>
          )}
          <ul className="space-y-2">
            {criteria.map((ac) => {
              const cfg = AC_STATUS_CONFIG[ac.status];
              return (
                <li key={ac.id} className="space-y-1.5 rounded-md border border-border p-2">
                  <div className="flex items-start justify-between gap-2">
                    <div className="space-y-1">
                      <span className="text-xs">{ac.description}</span>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge
                          variant="outline"
                          className="text-[10px]"
                          style={{ borderColor: cfg.color, color: cfg.color }}
                        >
                          {cfg.label}
                        </Badge>
                        <Badge variant="outline" className="text-[10px] capitalize">
                          {ac.category}
                        </Badge>
                        {candidateIssues.length > 0 && (
                          <select
                            value={ac.linked_issue_id ?? ''}
                            disabled={busyId === ac.id}
                            onChange={(e) => linkIssue(ac, e.target.value || null)}
                            title="Which issue implements this criterion (overrides the section's issue)"
                            className="h-5 max-w-[180px] truncate rounded border border-input bg-background px-1 text-[10px]"
                          >
                            <option value="">
                              Inherit section{sectionIssueNumber != null ? ` (#${sectionIssueNumber})` : ''}
                            </option>
                            {candidateIssues.map((iss) => (
                              <option key={iss.id} value={iss.id}>
                                #{iss.number} {iss.title}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                      {ac.evidence && (
                        <a
                          href={ac.evidence}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="block break-all text-[10px] text-primary underline"
                        >
                          {ac.evidence}
                        </a>
                      )}
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-6 w-6 shrink-0 p-0"
                      disabled={busyId === ac.id}
                      onClick={() => remove(ac)}
                    >
                      <Trash2 className="h-3 w-3" />
                    </Button>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Input
                      placeholder="Evidence (PR URL, test log, CI link)…"
                      className="h-7 min-w-[160px] flex-1 text-[11px]"
                      value={evidenceDraft[ac.id] ?? ac.evidence ?? ''}
                      onChange={(e) =>
                        setEvidenceDraft((d) => ({ ...d, [ac.id]: e.target.value }))
                      }
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 text-[11px]"
                      disabled={busyId === ac.id}
                      onClick={() => setStatus(ac, 'met')}
                    >
                      <Check className="mr-1 h-3 w-3" /> Met
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-7 text-[11px]"
                      disabled={busyId === ac.id}
                      onClick={() => setStatus(ac, 'waived')}
                    >
                      Waive
                    </Button>
                    {ac.status !== 'not_met' && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 text-[11px]"
                        disabled={busyId === ac.id}
                        onClick={() => setStatus(ac, 'not_met')}
                      >
                        Reset
                      </Button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          <div className="flex items-center gap-1.5 pt-1">
            <Input
              placeholder="New acceptance criterion…"
              className="h-7 flex-1 text-[11px]"
              value={newDesc}
              onChange={(e) => setNewDesc(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addCriterion();
                }
              }}
            />
            <select
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value)}
              className="h-7 rounded-md border border-input bg-background px-1.5 text-[11px] capitalize"
            >
              {AC_CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-[11px]"
              disabled={adding || !newDesc.trim()}
              onClick={addCriterion}
            >
              {adding ? <Loader2 className="h-3 w-3 animate-spin" /> : <Plus className="h-3 w-3" />}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
