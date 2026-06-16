'use client';

import { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { apiFetch } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  Plus,
  Search,
  Zap,
  MoreHorizontal,
  Edit,
  Trash2,
  Play,
  Pause,
  ChevronRight,
  CheckCircle,
  XCircle,
  Clock,
  AlertCircle,
  ArrowRight,
  GitBranch,
  FileText,
  Upload,
  MessageSquare,
  Package,
  Target,
  Tag,
  User,
  Kanban,
  Loader2,
  X,
  Shield,
} from 'lucide-react';
import Link from 'next/link';

// ── Trigger & Action metadata ──

const TRIGGERS = [
  { event: 'issue_created', name: 'Issue Created', icon: GitBranch, color: '#10B981',
    fields: ['issue.title', 'issue.priority', 'issue.state', 'actor.username'] },
  { event: 'issue_closed', name: 'Issue Closed', icon: CheckCircle, color: '#8B5CF6',
    fields: ['issue.title', 'issue.number', 'actor.username'] },
  { event: 'issue_state_changed', name: 'Issue State Changed', icon: GitBranch, color: '#3B82F6',
    fields: ['issue.title', 'old_state', 'new_state', 'actor.username'] },
  { event: 'issue_labeled', name: 'Label Added', icon: Tag, color: '#F59E0B',
    fields: ['issue.title', 'label.name', 'actor.username'] },
  { event: 'card_moved', name: 'Card Moved', icon: Kanban, color: '#EC4899',
    fields: ['card.id', 'from_column', 'to_column', 'project.name'] },
  { event: 'file_uploaded', name: 'File Uploaded', icon: Upload, color: '#06B6D4',
    fields: ['file.name', 'file.mime_type', 'file.folder.name', 'actor.username'] },
  { event: 'comment_added', name: 'Comment Added', icon: MessageSquare, color: '#64748B',
    fields: ['comment.body', 'issue.title', 'actor.username'] },
  { event: 'release_shipped', name: 'Release Shipped', icon: Package, color: '#EF4444',
    fields: ['release.name', 'release.state', 'actor.username'] },
  { event: 'milestone_closed', name: 'Milestone Closed', icon: Target, color: '#6366F1',
    fields: ['milestone.title', 'milestone.release.name'] },
  { event: 'document_revised', name: 'Document Revised', icon: FileText, color: '#F97316',
    fields: ['document.title', 'revision.number', 'actor.username'] },
];

const OPERATORS = [
  { value: 'equals', label: 'equals' },
  { value: 'not_equals', label: 'does not equal' },
  { value: 'contains', label: 'contains' },
  { value: 'starts_with', label: 'starts with' },
  { value: 'ends_with', label: 'ends with' },
  { value: 'in', label: 'is one of' },
  { value: 'not_in', label: 'is not one of' },
  { value: 'is_empty', label: 'is empty' },
  { value: 'is_not_empty', label: 'is not empty' },
];

const ACTIONS = [
  { type: 'change_issue_state', name: 'Change Issue State', icon: GitBranch,
    params: [{ key: 'state', label: 'State', type: 'select', options: ['open', 'closed'] }] },
  { type: 'add_label', name: 'Add Label', icon: Tag,
    params: [{ key: 'label', label: 'Label name', type: 'text' }] },
  { type: 'remove_label', name: 'Remove Label', icon: Tag,
    params: [{ key: 'label', label: 'Label name', type: 'text' }] },
  { type: 'assign_user', name: 'Assign User', icon: User,
    params: [{ key: 'username', label: 'Username', type: 'text' }] },
  { type: 'set_priority', name: 'Set Priority', icon: AlertCircle,
    params: [{ key: 'priority', label: 'Priority', type: 'select', options: ['low', 'normal', 'high', 'critical'] }] },
  { type: 'move_card', name: 'Move Card', icon: Kanban,
    params: [{ key: 'to_column', label: 'To column', type: 'text' }] },
  { type: 'create_comment', name: 'Create Comment', icon: MessageSquare,
    params: [{ key: 'body', label: 'Comment body (supports {{variables}})', type: 'textarea' }] },
  { type: 'set_milestone', name: 'Set Milestone', icon: Target,
    params: [{ key: 'milestone', label: 'Milestone name', type: 'text' }] },
  { type: 'set_release', name: 'Set Release', icon: Package,
    params: [{ key: 'release', label: 'Release name', type: 'text' }] },
  { type: 'notify', name: 'Send Notification', icon: Zap,
    params: [{ key: 'message', label: 'Message (supports {{variables}})', type: 'textarea' }] },
  { type: 'webhook', name: 'Call Webhook', icon: Zap,
    params: [
      { key: 'url', label: 'URL', type: 'text' },
      { key: 'method', label: 'Method', type: 'select', options: ['GET', 'POST', 'PUT'] },
    ] },
];

interface Condition {
  field: string;
  op: string;
  value: string;
}

interface Action {
  type: string;
  params: Record<string, string>;
}

interface AutomationRule {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  trigger_event: string;
  conditions: Condition[];
  condition_match: string;
  actions: Action[];
  execution_count: number;
  last_executed_at: string | null;
  created_at: string;
}

interface TransitionGate {
  id: string;
  repository_id: string;
  name: string;
  description: string | null;
  from_state: string;
  to_state: string;
  conditions: { type: string; params?: Record<string, string> }[];
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

interface AvailableConditionParam {
  key: string;
  label: string;
  type: string;
  options?: string[];
}

interface AvailableCondition {
  type: string;
  name: string;
  description: string;
  params: AvailableConditionParam[];
}

const STATE_OPTIONS = [
  { value: '*', label: 'Any state' },
  { value: 'open', label: 'Open' },
  { value: 'in_progress', label: 'In Progress' },
  { value: 'in_review', label: 'In Review' },
  { value: 'closed', label: 'Closed' },
];

function stateLabel(value: string) {
  return STATE_OPTIONS.find((s) => s.value === value)?.label || value;
}

// ── Mock Data ──

const mockRules: AutomationRule[] = [
  {
    id: 'rule-1',
    name: 'Auto-progress on design upload',
    description: 'When a design file is uploaded by the design team, move the linked card to Review',
    enabled: true,
    trigger_event: 'file_uploaded',
    conditions: [
      { field: 'actor.username', op: 'in', value: 'alice,bob' },
      { field: 'file.mime_type', op: 'starts_with', value: 'image/' },
    ],
    condition_match: 'all',
    actions: [
      { type: 'move_card', params: { to_column: 'In Review' } },
      { type: 'add_label', params: { label: 'design-ready' } },
      { type: 'create_comment', params: { body: 'Design assets uploaded by {{actor.username}}. Ready for review.' } },
    ],
    execution_count: 12,
    last_executed_at: '2024-01-20T14:30:00Z',
    created_at: '2024-01-05T10:00:00Z',
  },
  {
    id: 'rule-2',
    name: 'Critical bug escalation',
    description: 'When a critical priority issue is created, assign to lead and notify the team',
    enabled: true,
    trigger_event: 'issue_created',
    conditions: [
      { field: 'issue.priority', op: 'equals', value: 'critical' },
    ],
    condition_match: 'all',
    actions: [
      { type: 'assign_user', params: { username: 'alice' } },
      { type: 'add_label', params: { label: 'escalated' } },
      { type: 'notify', params: { message: 'Critical issue created: {{issue.title}}' } },
    ],
    execution_count: 3,
    last_executed_at: '2024-01-18T09:15:00Z',
    created_at: '2024-01-10T11:00:00Z',
  },
  {
    id: 'rule-3',
    name: 'Auto-close on release ship',
    description: 'When a release is shipped, close all linked issues',
    enabled: false,
    trigger_event: 'release_shipped',
    conditions: [],
    condition_match: 'all',
    actions: [
      { type: 'change_issue_state', params: { state: 'closed' } },
      { type: 'create_comment', params: { body: 'Closed by release {{release.name}}' } },
    ],
    execution_count: 0,
    last_executed_at: null,
    created_at: '2024-01-15T16:00:00Z',
  },
  {
    id: 'rule-4',
    name: 'Documentation reminder',
    description: 'When an issue is closed, add a documentation label if no docs exist',
    enabled: true,
    trigger_event: 'issue_closed',
    conditions: [
      { field: 'issue.title', op: 'contains', value: 'feature' },
    ],
    condition_match: 'all',
    actions: [
      { type: 'add_label', params: { label: 'needs-docs' } },
      { type: 'create_comment', params: { body: 'This feature may need documentation. Please update the docs.' } },
    ],
    execution_count: 5,
    last_executed_at: '2024-01-19T11:45:00Z',
    created_at: '2024-01-12T14:00:00Z',
  },
];

function relativeTime(dateStr: string): string {
  const days = Math.floor((Date.now() - new Date(dateStr).getTime()) / (1000 * 60 * 60 * 24));
  if (days === 0) return 'today';
  if (days === 1) return 'yesterday';
  if (days < 30) return `${days}d ago`;
  return `${Math.floor(days / 30)}mo ago`;
}

export default function AutomationsPage() {
  const params = useParams();
  const owner = params.owner as string;
  const repo = params.repo as string;

  const [rules, setRules] = useState<AutomationRule[]>([]);  // real data only; loaded from API
  const [search, setSearch] = useState('');
  const [showCreateDialog, setShowCreateDialog] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Transition Gates state
  const [gates, setGates] = useState<TransitionGate[]>([]);
  const [gatesLoading, setGatesLoading] = useState(false);
  const [showGateDialog, setShowGateDialog] = useState(false);
  const [gateError, setGateError] = useState<string | null>(null);
  const [editingGate, setEditingGate] = useState<TransitionGate | null>(null);
  const [availableConditions, setAvailableConditions] = useState<AvailableCondition[]>([]);
  const [gateName, setGateName] = useState('');
  const [gateDescription, setGateDescription] = useState('');
  const [gateFromState, setGateFromState] = useState('*');
  const [gateToState, setGateToState] = useState('closed');
  const [gateConditions, setGateConditions] = useState<{ type: string; params: Record<string, string> }[]>([]);

  // Fetch from API
  useEffect(() => {
    setLoading(true);
    apiFetch<{ rules: AutomationRule[]; total: number }>(`/repos/${owner}/${repo}/automations`)
      .then((data) => {
        if (data.rules && data.rules.length > 0) {
          setRules(data.rules);
        }
      })
      .catch(() => {}) // fallback to mock
      .finally(() => setLoading(false));
  }, [owner, repo]);

  // Fetch gates
  useEffect(() => {
    setGatesLoading(true);
    Promise.all([
      apiFetch<TransitionGate[]>(`/repos/${owner}/${repo}/gates`).catch(() => []),
      apiFetch<AvailableCondition[]>(`/repos/${owner}/${repo}/gates/conditions`).catch(() => []),
    ]).then(([gatesData, conditionsData]) => {
      setGates(Array.isArray(gatesData) ? gatesData : []);
      setAvailableConditions(Array.isArray(conditionsData) ? conditionsData : []);
    }).finally(() => setGatesLoading(false));
  }, [owner, repo]);

  // Create form state
  const [formName, setFormName] = useState('');
  const [formDescription, setFormDescription] = useState('');
  const [formTrigger, setFormTrigger] = useState('');
  const [formMatchMode, setFormMatchMode] = useState('all');
  const [formConditions, setFormConditions] = useState<Condition[]>([]);
  const [formActions, setFormActions] = useState<Action[]>([]);

  const filtered = rules.filter(
    (r) => !search ||
      r.name.toLowerCase().includes(search.toLowerCase()) ||
      r.description.toLowerCase().includes(search.toLowerCase())
  );

  const enabledCount = rules.filter((r) => r.enabled).length;
  const totalExecutions = rules.reduce((s, r) => s + r.execution_count, 0);

  const resetForm = () => {
    setFormName('');
    setFormDescription('');
    setFormTrigger('');
    setFormMatchMode('all');
    setFormConditions([]);
    setFormActions([]);
  };

  const handleToggle = (id: string) => {
    setRules((prev) =>
      prev.map((r) => (r.id === id ? { ...r, enabled: !r.enabled } : r))
    );
    // Also call API
    apiFetch(`/repos/${owner}/${repo}/automations/${id}/toggle`, { method: 'POST' }).catch(() => {});
  };

  const handleDelete = (id: string) => {
    setRules((prev) => prev.filter((r) => r.id !== id));
    apiFetch(`/repos/${owner}/${repo}/automations/${id}`, { method: 'DELETE' }).catch(() => {});
  };

  const handleCreate = async () => {
    if (!formName.trim() || !formTrigger) return;

    const payload = {
      name: formName.trim(),
      description: formDescription.trim(),
      trigger_event: formTrigger,
      conditions: formConditions,
      condition_match: formMatchMode,
      actions: formActions,
    };

    try {
      // Use the rule returned by the API (has the real DB id) to update state
      const created = await apiFetch<AutomationRule>(
        `/repos/${owner}/${repo}/automations`,
        { method: 'POST', body: JSON.stringify(payload) }
      );
      setRules((prev) => [created, ...prev]);
    } catch (err: any) {
      setError(err?.message || 'Failed to create automation rule');
      return; // leave state unchanged; keep dialog open so the user can retry
    }

    setError(null);
    resetForm();
    setShowCreateDialog(false);
  };

  const addCondition = () => {
    const trigger = TRIGGERS.find((t) => t.event === formTrigger);
    setFormConditions((prev) => [
      ...prev,
      { field: trigger?.fields[0] || '', op: 'equals', value: '' },
    ]);
  };

  const updateCondition = (index: number, updates: Partial<Condition>) => {
    setFormConditions((prev) =>
      prev.map((c, i) => (i === index ? { ...c, ...updates } : c))
    );
  };

  const removeCondition = (index: number) => {
    setFormConditions((prev) => prev.filter((_, i) => i !== index));
  };

  const addAction = () => {
    setFormActions((prev) => [...prev, { type: ACTIONS[0].type, params: {} }]);
  };

  const updateAction = (index: number, updates: Partial<Action>) => {
    setFormActions((prev) =>
      prev.map((a, i) => (i === index ? { ...a, ...updates } : a))
    );
  };

  const removeAction = (index: number) => {
    setFormActions((prev) => prev.filter((_, i) => i !== index));
  };

  const selectedTrigger = TRIGGERS.find((t) => t.event === formTrigger);

  // Gate helpers
  const resetGateForm = () => {
    setGateName('');
    setGateDescription('');
    setGateFromState('*');
    setGateToState('closed');
    setGateConditions([]);
    setEditingGate(null);
  };

  const openGateDialog = (gate?: TransitionGate) => {
    if (gate) {
      setEditingGate(gate);
      setGateName(gate.name);
      setGateDescription(gate.description || '');
      setGateFromState(gate.from_state);
      setGateToState(gate.to_state);
      setGateConditions(
        (gate.conditions || []).map((c) => ({
          type: c.type,
          params: (c.params || {}) as Record<string, string>,
        }))
      );
    } else {
      resetGateForm();
    }
    setGateError(null);
    setShowGateDialog(true);
  };

  const handleSaveGate = async () => {
    if (!gateName.trim() || !gateToState) return;

    const payload = {
      name: gateName.trim(),
      description: gateDescription.trim() || null,
      from_state: gateFromState,
      to_state: gateToState,
      conditions: gateConditions.map((c) => ({
        type: c.type,
        params: Object.fromEntries(Object.entries(c.params).filter(([, v]) => v)),
      })),
    };

    try {
      if (editingGate) {
        const updated = await apiFetch<TransitionGate>(
          `/repos/${owner}/${repo}/gates/${editingGate.id}`,
          { method: 'PATCH', body: JSON.stringify(payload) }
        );
        setGates((prev) => prev.map((g) => (g.id === editingGate.id ? updated : g)));
      } else {
        // Use the gate returned by the API (has the real DB id) to update state
        const created = await apiFetch<TransitionGate>(
          `/repos/${owner}/${repo}/gates`,
          { method: 'POST', body: JSON.stringify(payload) }
        );
        setGates((prev) => [created, ...prev]);
      }
    } catch (err: any) {
      // Do NOT insert a fake gate — surface the error and leave state unchanged
      setGateError(err?.message || 'Failed to save transition gate');
      return; // keep dialog open so the user can retry
    }

    setGateError(null);
    resetGateForm();
    setShowGateDialog(false);
  };

  const handleToggleGate = async (id: string) => {
    const gate = gates.find((g) => g.id === id);
    if (!gate) return;
    setGates((prev) =>
      prev.map((g) => (g.id === id ? { ...g, enabled: !g.enabled } : g))
    );
    try {
      await apiFetch(`/repos/${owner}/${repo}/gates/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled: !gate.enabled }),
      });
    } catch {}
  };

  const handleDeleteGate = async (id: string) => {
    setGates((prev) => prev.filter((g) => g.id !== id));
    try {
      await apiFetch(`/repos/${owner}/${repo}/gates/${id}`, { method: 'DELETE' });
    } catch {}
  };

  const addGateCondition = () => {
    const firstType = availableConditions[0]?.type || 'has_assignee';
    setGateConditions((prev) => [...prev, { type: firstType, params: {} }]);
  };

  const updateGateCondition = (index: number, updates: Partial<{ type: string; params: Record<string, string> }>) => {
    setGateConditions((prev) =>
      prev.map((c, i) => {
        if (i !== index) return c;
        if (updates.type && updates.type !== c.type) {
          return { type: updates.type, params: {} };
        }
        return { ...c, ...updates };
      })
    );
  };

  const removeGateCondition = (index: number) => {
    setGateConditions((prev) => prev.filter((_, i) => i !== index));
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Zap className="h-6 w-6 text-amber-500" />
            Automations
          </h1>
          <p className="text-muted-foreground text-sm mt-1">
            Automate workflows with event-driven rules
          </p>
        </div>
        <Button onClick={() => { resetForm(); setError(null); setShowCreateDialog(true); }}>
          <Plus className="h-4 w-4 mr-2" />
          New Rule
        </Button>
      </div>

      {/* Stats */}
      <div className="grid grid-cols-3 gap-3">
        <Card className="p-4">
          <div className="text-sm text-muted-foreground">Total Rules</div>
          <div className="text-2xl font-bold mt-1">{rules.length}</div>
        </Card>
        <Card className="p-4">
          <div className="text-sm text-muted-foreground">Active</div>
          <div className="text-2xl font-bold mt-1 text-green-600">{enabledCount}</div>
        </Card>
        <Card className="p-4">
          <div className="text-sm text-muted-foreground">Total Executions</div>
          <div className="text-2xl font-bold mt-1">{totalExecutions}</div>
        </Card>
      </div>

      {/* Search */}
      <div className="relative max-w-md">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
        <Input placeholder="Search rules..." value={search} onChange={(e) => setSearch(e.target.value)} className="pl-9" />
      </div>

      {/* Rules List */}
      {loading ? (
        <div className="flex justify-center py-8"><Loader2 className="h-6 w-6 animate-spin" /></div>
      ) : (
        <div className="space-y-3">
          {filtered.map((rule) => {
            const trigger = TRIGGERS.find((t) => t.event === rule.trigger_event);
            const TriggerIcon = trigger?.icon || Zap;

            return (
              <Card
                key={rule.id}
                className={`transition-all ${!rule.enabled ? 'opacity-60' : ''}`}
              >
                <CardContent className="p-5">
                  <div className="flex items-start justify-between">
                    <div className="flex items-start gap-4 flex-1 min-w-0">
                      {/* Trigger icon */}
                      <div
                        className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0"
                        style={{ backgroundColor: `${trigger?.color || '#64748B'}18` }}
                      >
                        <TriggerIcon className="h-5 w-5" style={{ color: trigger?.color }} />
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="font-semibold">{rule.name}</h3>
                          <Badge variant={rule.enabled ? 'default' : 'secondary'} className="text-xs">
                            {rule.enabled ? 'Active' : 'Disabled'}
                          </Badge>
                        </div>

                        {rule.description && (
                          <p className="text-sm text-muted-foreground mt-0.5">{rule.description}</p>
                        )}

                        {/* Rule flow summary */}
                        <div className="flex items-center gap-2 mt-2 text-xs flex-wrap">
                          <Badge variant="outline" className="font-mono" style={{ borderColor: trigger?.color, color: trigger?.color }}>
                            {trigger?.name || rule.trigger_event}
                          </Badge>

                          {rule.conditions.length > 0 && (
                            <>
                              <ArrowRight className="h-3 w-3 text-muted-foreground" />
                              <span className="text-muted-foreground">
                                {rule.conditions.length} condition{rule.conditions.length !== 1 ? 's' : ''} ({rule.condition_match})
                              </span>
                            </>
                          )}

                          <ArrowRight className="h-3 w-3 text-muted-foreground" />

                          <span className="text-muted-foreground">
                            {rule.actions.length} action{rule.actions.length !== 1 ? 's' : ''}
                          </span>

                          {rule.actions.map((a, i) => {
                            const actionDef = ACTIONS.find((ad) => ad.type === a.type);
                            return (
                              <Badge key={i} variant="secondary" className="text-xs font-normal">
                                {actionDef?.name || a.type}
                              </Badge>
                            );
                          })}
                        </div>

                        {/* Stats */}
                        <div className="flex items-center gap-4 mt-2 text-xs text-muted-foreground">
                          <span className="flex items-center gap-1">
                            <Play className="h-3 w-3" />
                            {rule.execution_count} executions
                          </span>
                          {rule.last_executed_at && (
                            <span className="flex items-center gap-1">
                              <Clock className="h-3 w-3" />
                              Last run {relativeTime(rule.last_executed_at)}
                            </span>
                          )}
                          <span className="flex items-center gap-1">
                            <Clock className="h-3 w-3" />
                            Created {relativeTime(rule.created_at)}
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* Actions */}
                    <div className="flex items-center gap-2 flex-shrink-0 ml-4">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleToggle(rule.id)}
                        title={rule.enabled ? 'Disable' : 'Enable'}
                      >
                        {rule.enabled ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                      </Button>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="sm" className="h-8 w-8 p-0">
                            <MoreHorizontal className="h-4 w-4" />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem>
                            <Edit className="h-4 w-4 mr-2" />
                            Edit
                          </DropdownMenuItem>
                          <DropdownMenuItem>
                            <Play className="h-4 w-4 mr-2" />
                            Test Run
                          </DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem className="text-red-600" onClick={() => handleDelete(rule.id)}>
                            <Trash2 className="h-4 w-4 mr-2" />
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                  </div>
                </CardContent>
              </Card>
            );
          })}

          {filtered.length === 0 && (
            <Card className="py-12 text-center">
              <CardContent>
                <Zap className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
                <h3 className="font-semibold mb-1">No automation rules</h3>
                <p className="text-sm text-muted-foreground mb-4">
                  Create your first rule to automate workflows.
                </p>
                <Button onClick={() => { resetForm(); setError(null); setShowCreateDialog(true); }}>
                  <Plus className="h-4 w-4 mr-2" />
                  Create Rule
                </Button>
              </CardContent>
            </Card>
          )}
        </div>
      )}

      {/* Create Rule Dialog */}
      <Dialog open={showCreateDialog} onOpenChange={(open) => { if (!open) { setShowCreateDialog(false); resetForm(); setError(null); } }}>
        <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Zap className="h-5 w-5 text-amber-500" />
              Create Automation Rule
            </DialogTitle>
            <DialogDescription>
              Define a trigger, conditions, and actions for this automation.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-6 py-2">
            {/* Name & Description */}
            <div className="space-y-3">
              <div>
                <label className="text-sm font-medium">Rule Name</label>
                <Input placeholder="e.g. Auto-progress on design upload" value={formName} onChange={(e) => setFormName(e.target.value)} className="mt-1" />
              </div>
              <div>
                <label className="text-sm font-medium">Description (optional)</label>
                <Input placeholder="What does this rule do?" value={formDescription} onChange={(e) => setFormDescription(e.target.value)} className="mt-1" />
              </div>
            </div>

            {/* Trigger */}
            <div className="space-y-2">
              <label className="text-sm font-medium">When this happens...</label>
              <div className="grid grid-cols-2 gap-2">
                {TRIGGERS.map((t) => {
                  const Icon = t.icon;
                  const isSelected = formTrigger === t.event;
                  return (
                    <button
                      key={t.event}
                      type="button"
                      className={`flex items-center gap-2 p-3 rounded-lg border text-left text-sm transition-all ${
                        isSelected
                          ? 'border-primary bg-primary/5 ring-1 ring-primary'
                          : 'hover:bg-muted/50'
                      }`}
                      onClick={() => { setFormTrigger(t.event); setFormConditions([]); }}
                    >
                      <div className="w-8 h-8 rounded flex items-center justify-center" style={{ backgroundColor: `${t.color}18` }}>
                        <Icon className="h-4 w-4" style={{ color: t.color }} />
                      </div>
                      <span className="font-medium">{t.name}</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Conditions */}
            {formTrigger && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <label className="text-sm font-medium">If these conditions are met...</label>
                  <Select value={formMatchMode} onValueChange={setFormMatchMode}>
                    <SelectTrigger className="w-28 h-8 text-xs">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">Match ALL</SelectItem>
                      <SelectItem value="any">Match ANY</SelectItem>
                    </SelectContent>
                  </Select>
                </div>

                {formConditions.map((cond, i) => (
                  <div key={i} className="flex items-center gap-2 p-3 border rounded-lg bg-muted/20">
                    <Select value={cond.field} onValueChange={(v) => updateCondition(i, { field: v })}>
                      <SelectTrigger className="w-44 h-8 text-xs">
                        <SelectValue placeholder="Field" />
                      </SelectTrigger>
                      <SelectContent>
                        {selectedTrigger?.fields.map((f) => (
                          <SelectItem key={f} value={f}>{f}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>

                    <Select value={cond.op} onValueChange={(v) => updateCondition(i, { op: v })}>
                      <SelectTrigger className="w-36 h-8 text-xs">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        {OPERATORS.map((op) => (
                          <SelectItem key={op.value} value={op.value}>{op.label}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>

                    {!['is_empty', 'is_not_empty'].includes(cond.op) && (
                      <Input
                        className="flex-1 h-8 text-xs"
                        placeholder="Value"
                        value={cond.value}
                        onChange={(e) => updateCondition(i, { value: e.target.value })}
                      />
                    )}

                    <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => removeCondition(i)}>
                      <X className="h-3 w-3" />
                    </Button>
                  </div>
                ))}

                <Button variant="outline" size="sm" onClick={addCondition}>
                  <Plus className="h-3 w-3 mr-1" />
                  Add Condition
                </Button>
              </div>
            )}

            {/* Actions */}
            {formTrigger && (
              <div className="space-y-3">
                <label className="text-sm font-medium">Then do this...</label>

                {formActions.map((action, i) => {
                  const actionDef = ACTIONS.find((a) => a.type === action.type);
                  return (
                    <div key={i} className="p-3 border rounded-lg bg-muted/20 space-y-2">
                      <div className="flex items-center gap-2">
                        <Select value={action.type} onValueChange={(v) => updateAction(i, { type: v, params: {} })}>
                          <SelectTrigger className="w-48 h-8 text-xs">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {ACTIONS.map((a) => (
                              <SelectItem key={a.type} value={a.type}>{a.name}</SelectItem>
                            ))}
                          </SelectContent>
                        </Select>

                        <div className="flex-1" />

                        <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => removeAction(i)}>
                          <X className="h-3 w-3" />
                        </Button>
                      </div>

                      {/* Action params */}
                      {actionDef?.params.map((param) => (
                        <div key={param.key} className="flex items-center gap-2">
                          <label className="text-xs text-muted-foreground w-24 flex-shrink-0">{param.label}</label>
                          {param.type === 'select' ? (
                            <Select
                              value={action.params[param.key] || ''}
                              onValueChange={(v) => updateAction(i, { params: { ...action.params, [param.key]: v } })}
                            >
                              <SelectTrigger className="h-8 text-xs flex-1">
                                <SelectValue placeholder={`Select ${param.label}`} />
                              </SelectTrigger>
                              <SelectContent>
                                {param.options?.map((o) => (
                                  <SelectItem key={o} value={o}>{o}</SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          ) : param.type === 'textarea' ? (
                            <textarea
                              className="flex-1 rounded-md border border-input bg-background px-3 py-1.5 text-xs min-h-[60px]"
                              placeholder={param.label}
                              value={action.params[param.key] || ''}
                              onChange={(e) => updateAction(i, { params: { ...action.params, [param.key]: e.target.value } })}
                            />
                          ) : (
                            <Input
                              className="h-8 text-xs flex-1"
                              placeholder={param.label}
                              value={action.params[param.key] || ''}
                              onChange={(e) => updateAction(i, { params: { ...action.params, [param.key]: e.target.value } })}
                            />
                          )}
                        </div>
                      ))}
                    </div>
                  );
                })}

                <Button variant="outline" size="sm" onClick={addAction}>
                  <Plus className="h-3 w-3 mr-1" />
                  Add Action
                </Button>
              </div>
            )}
          </div>

          {error && (
            <p className="flex items-center gap-2 text-sm text-red-600">
              <AlertCircle className="h-4 w-4 flex-shrink-0" />
              {error}
            </p>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowCreateDialog(false); resetForm(); setError(null); }}>
              Cancel
            </Button>
            <Button
              onClick={handleCreate}
              disabled={!formName.trim() || !formTrigger || formActions.length === 0}
            >
              <Zap className="h-4 w-4 mr-2" />
              Create Rule
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* ── Transition Gates Section ── */}
      <div className="space-y-4 mt-10">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl font-bold flex items-center gap-2">
              <Shield className="h-5 w-5 text-blue-500" />
              Transition Gates
            </h2>
            <p className="text-muted-foreground text-sm mt-1">
              Rules that must pass before an issue can change state
            </p>
          </div>
          <Button onClick={() => openGateDialog()}>
            <Plus className="h-4 w-4 mr-2" />
            New Gate
          </Button>
        </div>

        {gatesLoading ? (
          <div className="flex justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin" />
          </div>
        ) : gates.length === 0 ? (
          <Card className="py-12 text-center">
            <CardContent>
              <Shield className="h-10 w-10 text-muted-foreground mx-auto mb-3" />
              <h3 className="font-semibold mb-1">No transition gates</h3>
              <p className="text-sm text-muted-foreground mb-4">
                Create gates to enforce rules before issues can change state.
              </p>
              <Button onClick={() => openGateDialog()}>
                <Plus className="h-4 w-4 mr-2" />
                Create Gate
              </Button>
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-3">
            {gates.map((gate) => (
              <Card
                key={gate.id}
                className={`transition-all ${!gate.enabled ? 'opacity-60' : ''}`}
              >
                <CardContent className="p-5">
                  <div className="flex items-start justify-between">
                    <div className="flex items-start gap-4 flex-1 min-w-0">
                      <div className="w-10 h-10 rounded-lg flex items-center justify-center flex-shrink-0 bg-blue-500/10">
                        <Shield className="h-5 w-5 text-blue-500" />
                      </div>

                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h3 className="font-semibold">{gate.name}</h3>
                          <Badge variant={gate.enabled ? 'default' : 'secondary'} className="text-xs">
                            {gate.enabled ? 'Active' : 'Disabled'}
                          </Badge>
                        </div>

                        {gate.description && (
                          <p className="text-sm text-muted-foreground mt-0.5">{gate.description}</p>
                        )}

                        <div className="flex items-center gap-2 mt-2 text-xs flex-wrap">
                          <Badge variant="outline" className="font-mono">
                            {stateLabel(gate.from_state)}
                          </Badge>
                          <ArrowRight className="h-3 w-3 text-muted-foreground" />
                          <Badge variant="outline" className="font-mono">
                            {stateLabel(gate.to_state)}
                          </Badge>

                          {gate.conditions.length > 0 && (
                            <>
                              <span className="text-muted-foreground ml-2">
                                {gate.conditions.length} condition{gate.conditions.length !== 1 ? 's' : ''}
                              </span>
                              {gate.conditions.map((c, i) => {
                                const condDef = availableConditions.find((ac) => ac.type === c.type);
                                return (
                                  <Badge key={i} variant="secondary" className="text-xs font-normal">
                                    {condDef?.name || c.type}
                                  </Badge>
                                );
                              })}
                            </>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 flex-shrink-0 ml-4">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => handleToggleGate(gate.id)}
                        title={gate.enabled ? 'Disable' : 'Enable'}
                      >
                        {gate.enabled ? <Pause className="h-4 w-4" /> : <Play className="h-4 w-4" />}
                      </Button>
                      <DropdownMenu>
                        <DropdownMenuTrigger asChild>
                          <Button variant="ghost" size="sm" className="h-8 w-8 p-0">
                            <MoreHorizontal className="h-4 w-4" />
                          </Button>
                        </DropdownMenuTrigger>
                        <DropdownMenuContent align="end">
                          <DropdownMenuItem onClick={() => openGateDialog(gate)}>
                            <Edit className="h-4 w-4 mr-2" />
                            Edit
                          </DropdownMenuItem>
                          <DropdownMenuSeparator />
                          <DropdownMenuItem className="text-red-600" onClick={() => handleDeleteGate(gate.id)}>
                            <Trash2 className="h-4 w-4 mr-2" />
                            Delete
                          </DropdownMenuItem>
                        </DropdownMenuContent>
                      </DropdownMenu>
                    </div>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </div>

      {/* Create/Edit Gate Dialog */}
      <Dialog open={showGateDialog} onOpenChange={(open) => { if (!open) { setShowGateDialog(false); resetGateForm(); setGateError(null); } }}>
        <DialogContent className="max-w-2xl max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-blue-500" />
              {editingGate ? 'Edit Transition Gate' : 'Create Transition Gate'}
            </DialogTitle>
            <DialogDescription>
              Define conditions that must be met before an issue can change state.
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-6 py-2">
            {/* Name & Description */}
            <div className="space-y-3">
              <div>
                <label className="text-sm font-medium">Gate Name</label>
                <Input
                  placeholder="e.g. Require approved design doc before closing"
                  value={gateName}
                  onChange={(e) => setGateName(e.target.value)}
                  className="mt-1"
                />
              </div>
              <div>
                <label className="text-sm font-medium">Description (optional)</label>
                <Input
                  placeholder="What does this gate enforce?"
                  value={gateDescription}
                  onChange={(e) => setGateDescription(e.target.value)}
                  className="mt-1"
                />
              </div>
            </div>

            {/* State transition */}
            <div className="space-y-3">
              <label className="text-sm font-medium">State Transition</label>
              <div className="flex items-center gap-3">
                <div className="flex-1">
                  <label className="text-xs text-muted-foreground">From State</label>
                  <Select value={gateFromState} onValueChange={setGateFromState}>
                    <SelectTrigger className="h-9 mt-1">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {STATE_OPTIONS.map((s) => (
                        <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
                <ArrowRight className="h-4 w-4 text-muted-foreground mt-5" />
                <div className="flex-1">
                  <label className="text-xs text-muted-foreground">To State</label>
                  <Select value={gateToState} onValueChange={setGateToState}>
                    <SelectTrigger className="h-9 mt-1">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {STATE_OPTIONS.filter((s) => s.value !== '*').map((s) => (
                        <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>
              </div>
            </div>

            {/* Conditions */}
            <div className="space-y-3">
              <label className="text-sm font-medium">Conditions (all must pass)</label>

              {gateConditions.map((cond, i) => {
                const condDef = availableConditions.find((ac) => ac.type === cond.type);
                return (
                  <div key={i} className="p-3 border rounded-lg bg-muted/20 space-y-2">
                    <div className="flex items-center gap-2">
                      <Select value={cond.type} onValueChange={(v) => updateGateCondition(i, { type: v })}>
                        <SelectTrigger className="flex-1 h-8 text-xs">
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {availableConditions.map((ac) => (
                            <SelectItem key={ac.type} value={ac.type}>{ac.name}</SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <Button variant="ghost" size="sm" className="h-8 w-8 p-0" onClick={() => removeGateCondition(i)}>
                        <X className="h-3 w-3" />
                      </Button>
                    </div>

                    {condDef && (
                      <p className="text-xs text-muted-foreground">{condDef.description}</p>
                    )}

                    {condDef?.params.map((param) => (
                      <div key={param.key} className="flex items-center gap-2">
                        <label className="text-xs text-muted-foreground w-36 flex-shrink-0">{param.label}</label>
                        {param.type === 'select' ? (
                          <Select
                            value={cond.params[param.key] || ''}
                            onValueChange={(v) =>
                              updateGateCondition(i, { params: { ...cond.params, [param.key]: v } })
                            }
                          >
                            <SelectTrigger className="h-8 text-xs flex-1">
                              <SelectValue placeholder="Select..." />
                            </SelectTrigger>
                            <SelectContent>
                              {param.options?.map((o) => (
                                <SelectItem key={o} value={o}>{o}</SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        ) : (
                          <Input
                            className="h-8 text-xs flex-1"
                            placeholder={param.label}
                            value={cond.params[param.key] || ''}
                            onChange={(e) =>
                              updateGateCondition(i, { params: { ...cond.params, [param.key]: e.target.value } })
                            }
                          />
                        )}
                      </div>
                    ))}
                  </div>
                );
              })}

              <Button variant="outline" size="sm" onClick={addGateCondition}>
                <Plus className="h-3 w-3 mr-1" />
                Add Condition
              </Button>
            </div>
          </div>

          {gateError && (
            <p className="flex items-center gap-2 text-sm text-red-600">
              <AlertCircle className="h-4 w-4 flex-shrink-0" />
              {gateError}
            </p>
          )}

          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowGateDialog(false); resetGateForm(); setGateError(null); }}>
              Cancel
            </Button>
            <Button
              onClick={handleSaveGate}
              disabled={!gateName.trim() || !gateToState || gateConditions.length === 0}
            >
              <Shield className="h-4 w-4 mr-2" />
              {editingGate ? 'Update Gate' : 'Create Gate'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}