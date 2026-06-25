'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import {
  Bot,
  Search,
  Copy,
  ClipboardList,
  FileText,
  GitPullRequest,
  Link2,
  ShieldCheck,
  Loader2,
  CheckCircle2,
  AlertTriangle,
} from 'lucide-react';

// --- Types ---

interface SpecSectionContext {
  id: string;
  title: string;
  status: string;
  agent_assignment?: string | null;
  issue_number?: number | null;
  pr_url?: string | null;
  feedback: { body: string; resolved: boolean }[];
}

interface LinkedPR {
  number: number;
  title: string;
  url: string;
  state: string;
  author?: string;
}

interface RelatedIssue {
  number: number;
  title: string;
  state: string;
  labels?: string[];
}

interface GateRule {
  id: string;
  name: string;
  description?: string;
  type: string;
  status?: string;
}

interface AgentContext {
  task: {
    issue_number: number;
    title: string;
    body?: string;
    state: string;
    labels?: string[];
    assignees?: string[];
  };
  spec_sections: SpecSectionContext[];
  linked_prs: LinkedPR[];
  related_issues: RelatedIssue[];
  constraints: GateRule[];
}

// --- Status helpers ---

const STATUS_COLORS: Record<string, string> = {
  not_started: '#94A3B8',
  in_progress: '#3B82F6',
  implemented: '#10B981',
  reviewed: '#8B5CF6',
};

function statusLabel(status: string) {
  return status.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function StatusBadge({ status }: { status: string }) {
  const color = STATUS_COLORS[status] || '#94A3B8';
  return (
    <Badge
      variant="outline"
      className="text-[11px] font-medium"
      style={{ borderColor: color, color }}
    >
      {statusLabel(status)}
    </Badge>
  );
}

// --- Helper to format context as a prompt ---

function formatAsPrompt(ctx: AgentContext): string {
  const lines: string[] = [];

  lines.push('# Agent Task Context');
  lines.push('');
  lines.push(`## Task: #${ctx.task.issue_number} - ${ctx.task.title}`);
  lines.push(`State: ${ctx.task.state}`);
  if (ctx.task.labels && ctx.task.labels.length > 0) {
    lines.push(`Labels: ${ctx.task.labels.join(', ')}`);
  }
  if (ctx.task.assignees && ctx.task.assignees.length > 0) {
    lines.push(`Assignees: ${ctx.task.assignees.join(', ')}`);
  }
  if (ctx.task.body) {
    lines.push('');
    lines.push('### Description');
    lines.push(ctx.task.body);
  }

  if (ctx.spec_sections.length > 0) {
    lines.push('');
    lines.push('## Spec Sections');
    for (const s of ctx.spec_sections) {
      lines.push(`- **${s.title}** (${statusLabel(s.status)})`);
      if (s.agent_assignment) lines.push(`  Agent: ${s.agent_assignment}`);
      if (s.issue_number) lines.push(`  Issue: #${s.issue_number}`);
      if (s.pr_url) lines.push(`  PR: ${s.pr_url}`);
      const unresolved = s.feedback.filter((f) => !f.resolved);
      if (unresolved.length > 0) {
        lines.push(`  Unresolved feedback:`);
        for (const f of unresolved) {
          lines.push(`    - ${f.body}`);
        }
      }
    }
  }

  if (ctx.linked_prs.length > 0) {
    lines.push('');
    lines.push('## Linked PRs');
    for (const pr of ctx.linked_prs) {
      lines.push(`- #${pr.number}: ${pr.title} (${pr.state}) ${pr.url}`);
    }
  }

  if (ctx.related_issues.length > 0) {
    lines.push('');
    lines.push('## Related Issues');
    for (const issue of ctx.related_issues) {
      lines.push(`- #${issue.number}: ${issue.title} (${issue.state})`);
    }
  }

  if (ctx.constraints.length > 0) {
    lines.push('');
    lines.push('## Constraints / Gate Rules');
    for (const g of ctx.constraints) {
      lines.push(`- **${g.name}** (${g.type})${g.description ? ': ' + g.description : ''}`);
    }
  }

  return lines.join('\n');
}

// --- Page ---

export default function AgentContextPage() {
  const params = useParams<{ owner: string; repo: string }>();
  const owner = params.owner;
  const repo = params.repo;

  const [issueNumber, setIssueNumber] = useState('');
  const [context, setContext] = useState<AgentContext | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<'json' | 'prompt' | null>(null);

  // Beads integration state
  const [queue, setQueue] = useState<any[]>([]);
  const [queueLoading, setQueueLoading] = useState(false);
  const [apiKey, setApiKey] = useState<string | null>(null);
  const [beadsAvailable, setBeadsAvailable] = useState<boolean | null>(null);
  const [claimingId, setClaimingId] = useState<string | null>(null);

  // Load queue and check Tasks status on mount (and when the repo changes).
  useEffect(() => {
    apiFetch<{ available: boolean }>(`/repos/${owner}/${repo}/tasks/status`)
      .then((d) => setBeadsAvailable(d.available))
      .catch(() => setBeadsAvailable(false));
    loadQueue();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [owner, repo]);

  async function loadQueue() {
    setQueueLoading(true);
    try {
      const data = await apiFetch<{ tasks: any[] }>(`/repos/${owner}/${repo}/tasks/queue`);
      setQueue(data.tasks || []);
    } catch { setQueue([]); }
    finally { setQueueLoading(false); }
  }

  async function handleClaim(sectionId: string, issueNum?: number) {
    setClaimingId(sectionId);
    try {
      await apiFetch(`/repos/${owner}/${repo}/agent/claim-issue?issue_number=${issueNum || 0}`, {
        method: 'POST',
        body: JSON.stringify({ agent_name: 'web-user' }),
      });
      loadQueue();
    } catch {}
    finally { setClaimingId(null); }
  }

  async function generateApiKey() {
    try {
      const data = await apiFetch<{ api_key: string }>(`/repos/${owner}/${repo}/tasks/api-key`, { method: 'POST' });
      setApiKey(data.api_key);
    } catch {}
  }

  const handleLoadContext = async () => {
    if (!issueNumber.trim()) return;
    setLoading(true);
    setError(null);
    setContext(null);
    try {
      const data = await apiFetch<AgentContext>(
        `/repos/${owner}/${repo}/agent/context?issue_number=${encodeURIComponent(issueNumber.trim())}`
      );
      setContext(data);
    } catch (err: any) {
      setError(err.message || 'Failed to load agent context');
    } finally {
      setLoading(false);
    }
  };

  const handleCopyJSON = async () => {
    if (!context) return;
    await navigator.clipboard.writeText(JSON.stringify(context, null, 2));
    setCopied('json');
    setTimeout(() => setCopied(null), 2000);
  };

  const handleCopyPrompt = async () => {
    if (!context) return;
    await navigator.clipboard.writeText(formatAsPrompt(context));
    setCopied('prompt');
    setTimeout(() => setCopied(null), 2000);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Bot className="h-6 w-6" />
            Agent Context
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            Load the full context for an issue to pass to an AI agent.
          </p>
        </div>
      </div>

      {/* Beads Status + Work Queue */}
      <div className="grid gap-4 md:grid-cols-2">
        {/* Work Queue */}
        <Card>
          <CardHeader className="pb-3">
            <div className="flex items-center justify-between">
              <CardTitle className="text-sm font-semibold">Work Queue</CardTitle>
              <div className="flex items-center gap-2">
                {beadsAvailable !== null && (
                  <Badge variant={beadsAvailable ? 'default' : 'secondary'} className="text-[10px]">
                    {beadsAvailable ? 'Tasks connected' : 'Tasks offline'}
                  </Badge>
                )}
                <Button variant="ghost" size="sm" onClick={loadQueue} disabled={queueLoading}>
                  {queueLoading ? <Loader2 className="h-3 w-3 animate-spin" /> : '↻'}
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent className="space-y-2">
            {queue.length > 0 ? queue.map((task) => (
              <div key={task.id} className="flex items-center justify-between p-2 border rounded text-sm">
                <div className="min-w-0 flex-1">
                  <span className="font-medium truncate block">{task.title}</span>
                  <span className="text-xs text-muted-foreground">{task.bead_id || 'No task'} · pos {task.position}</span>
                </div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={claimingId === task.id || !task.issue_number}
                  title={!task.issue_number ? 'No linked issue to claim' : undefined}
                  onClick={() => handleClaim(task.id, task.issue_number)}
                >
                  {claimingId === task.id ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Claim'}
                </Button>
              </div>
            )) : (
              <p className="text-xs text-muted-foreground py-4 text-center">
                {queueLoading ? 'Loading...' : 'No tasks in queue. All sections are claimed or completed.'}
              </p>
            )}
          </CardContent>
        </Card>

        {/* API Key + Quick Actions */}
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-sm font-semibold">Agent Access</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div>
              <p className="text-xs text-muted-foreground mb-2">API Key for agent authentication:</p>
              {apiKey ? (
                <div className="flex items-center gap-2">
                  <code className="text-xs bg-muted px-2 py-1 rounded font-mono flex-1 truncate">{apiKey}</code>
                  <Button variant="ghost" size="sm" onClick={() => { navigator.clipboard.writeText(apiKey); }}>
                    <Copy className="h-3 w-3" />
                  </Button>
                </div>
              ) : (
                <Button variant="outline" size="sm" onClick={generateApiKey}>Generate API Key</Button>
              )}
            </div>
            <Separator />
            <div className="space-y-1.5">
              <p className="text-xs font-medium">Quick Agent Endpoints:</p>
              <code className="text-[10px] bg-muted px-2 py-1 rounded block">GET /agent/context?issue_number=N</code>
              <code className="text-[10px] bg-muted px-2 py-1 rounded block">POST /agent/claim-issue?issue_number=N</code>
              <code className="text-[10px] bg-muted px-2 py-1 rounded block">PATCH /agent/sections/ID/status</code>
              <code className="text-[10px] bg-muted px-2 py-1 rounded block">GET /tasks/queue</code>
              <code className="text-[10px] bg-muted px-2 py-1 rounded block">POST /agent/report-blocker?issue_number=N</code>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Context Loader */}
      <Card>
        <CardContent className="pt-6">
          <div className="flex items-end gap-3">
            <div className="flex-1 max-w-xs space-y-2">
              <label htmlFor="issue-number" className="text-sm font-medium">
                Issue Number
              </label>
              <Input
                id="issue-number"
                type="number"
                placeholder="e.g. 12"
                value={issueNumber}
                onChange={(e) => setIssueNumber(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleLoadContext();
                }}
              />
            </div>
            <Button onClick={handleLoadContext} disabled={loading || !issueNumber.trim()}>
              {loading ? (
                <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
              ) : (
                <Search className="h-4 w-4 mr-1.5" />
              )}
              {loading ? 'Loading...' : 'Load Context'}
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Error */}
      {error && (
        <div className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 text-sm text-red-800 dark:border-red-700 dark:bg-red-950 dark:text-red-200 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Context display */}
      {context && (
        <div className="space-y-6">
          {/* Copy buttons */}
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" onClick={handleCopyJSON}>
              <Copy className="h-4 w-4 mr-1.5" />
              {copied === 'json' ? 'Copied!' : 'Copy as JSON'}
            </Button>
            <Button variant="outline" size="sm" onClick={handleCopyPrompt}>
              <ClipboardList className="h-4 w-4 mr-1.5" />
              {copied === 'prompt' ? 'Copied!' : 'Copy as Prompt'}
            </Button>
          </div>

          {/* Task */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm font-semibold flex items-center gap-2">
                <ClipboardList className="h-4 w-4" />
                Task
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <h3 className="font-semibold text-base">
                    #{context.task.issue_number} {context.task.title}
                  </h3>
                  {context.task.labels && context.task.labels.length > 0 && (
                    <div className="flex flex-wrap gap-1 mt-2">
                      {context.task.labels.map((label) => (
                        <Badge key={label} variant="secondary" className="text-[10px]">
                          {label}
                        </Badge>
                      ))}
                    </div>
                  )}
                </div>
                <Badge
                  variant={context.task.state === 'open' ? 'default' : 'secondary'}
                  className="shrink-0"
                >
                  {context.task.state}
                </Badge>
              </div>
              {context.task.assignees && context.task.assignees.length > 0 && (
                <div className="text-muted-foreground">
                  Assignees: {context.task.assignees.join(', ')}
                </div>
              )}
              {context.task.body && (
                <>
                  <Separator />
                  <pre className="whitespace-pre-wrap text-sm font-mono bg-muted/50 rounded-md p-3 max-h-60 overflow-auto">
                    {context.task.body}
                  </pre>
                </>
              )}
            </CardContent>
          </Card>

          {/* Spec Sections */}
          {context.spec_sections.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <FileText className="h-4 w-4" />
                  Spec Sections ({context.spec_sections.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                {context.spec_sections.map((section) => {
                  const unresolvedFeedback = section.feedback.filter((f) => !f.resolved);
                  return (
                    <div
                      key={section.id}
                      className="rounded-md border p-3 space-y-2 text-sm"
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium">{section.title}</span>
                        <StatusBadge status={section.status} />
                      </div>
                      <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
                        {section.agent_assignment && (
                          <span>Agent: {section.agent_assignment}</span>
                        )}
                        {section.issue_number && (
                          <span>Issue: #{section.issue_number}</span>
                        )}
                        {section.pr_url && (
                          <a
                            href={section.pr_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-primary underline"
                          >
                            PR
                          </a>
                        )}
                        <span>
                          Feedback: {unresolvedFeedback.length} unresolved
                        </span>
                      </div>
                      {unresolvedFeedback.length > 0 && (
                        <div className="space-y-1 pl-3 border-l-2 border-amber-300">
                          {unresolvedFeedback.map((fb, i) => (
                            <div
                              key={i}
                              className="text-xs text-amber-700 dark:text-amber-300 flex items-start gap-1.5"
                            >
                              <AlertTriangle className="h-3 w-3 mt-0.5 shrink-0" />
                              <span>{fb.body}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </CardContent>
            </Card>
          )}

          {/* Linked PRs */}
          {context.linked_prs.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <GitPullRequest className="h-4 w-4" />
                  Linked PRs ({context.linked_prs.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {context.linked_prs.map((pr) => (
                  <div
                    key={pr.number}
                    className="flex items-center justify-between rounded-md border p-3 text-sm"
                  >
                    <div className="flex items-center gap-2">
                      <GitPullRequest className="h-3.5 w-3.5 text-muted-foreground" />
                      <a
                        href={pr.url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="font-medium text-primary underline"
                      >
                        #{pr.number}
                      </a>
                      <span>{pr.title}</span>
                      {pr.author && (
                        <span className="text-xs text-muted-foreground">
                          by {pr.author}
                        </span>
                      )}
                    </div>
                    <Badge
                      variant={pr.state === 'open' ? 'default' : 'secondary'}
                      className="text-[10px]"
                    >
                      {pr.state}
                    </Badge>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {/* Related Issues */}
          {context.related_issues.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <Link2 className="h-4 w-4" />
                  Related Issues ({context.related_issues.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {context.related_issues.map((issue) => (
                  <div
                    key={issue.number}
                    className="flex items-center justify-between rounded-md border p-3 text-sm"
                  >
                    <div className="flex items-center gap-2">
                      <span className="font-medium">#{issue.number}</span>
                      <span>{issue.title}</span>
                      {issue.labels && issue.labels.length > 0 && (
                        <div className="flex gap-1">
                          {issue.labels.map((l) => (
                            <Badge key={l} variant="outline" className="text-[10px]">
                              {l}
                            </Badge>
                          ))}
                        </div>
                      )}
                    </div>
                    <Badge
                      variant={issue.state === 'open' ? 'default' : 'secondary'}
                      className="text-[10px]"
                    >
                      {issue.state}
                    </Badge>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {/* Constraints */}
          {context.constraints.length > 0 && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4" />
                  Constraints ({context.constraints.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {context.constraints.map((gate) => (
                  <div
                    key={gate.id}
                    className="rounded-md border p-3 text-sm space-y-1"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-medium">{gate.name}</span>
                      <Badge variant="outline" className="text-[10px]">
                        {gate.type}
                      </Badge>
                    </div>
                    {gate.description && (
                      <p className="text-xs text-muted-foreground">{gate.description}</p>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {/* Raw JSON (collapsed) */}
          <details className="group">
            <summary className="cursor-pointer text-sm font-medium text-muted-foreground hover:text-foreground transition-colors">
              View raw JSON
            </summary>
            <pre className="mt-2 rounded-md bg-muted/50 p-4 text-xs font-mono overflow-auto max-h-96 border">
              {JSON.stringify(context, null, 2)}
            </pre>
          </details>
        </div>
      )}

      {/* Empty state */}
      {!context && !loading && !error && (
        <div className="flex flex-col items-center justify-center py-16 text-center">
          <Bot className="h-12 w-12 text-muted-foreground/40 mb-4" />
          <h3 className="text-lg font-medium text-muted-foreground">No context loaded</h3>
          <p className="text-sm text-muted-foreground/60 mt-1 max-w-sm">
            Enter an issue number above and click &quot;Load Context&quot; to see the full
            agent context including spec sections, linked PRs, and constraints.
          </p>
        </div>
      )}
    </div>
  );
}
