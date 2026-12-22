'use client';

import { useState, useEffect, useCallback, useRef } from 'react';
import { apiFetch } from '@/lib/use-api';
import { useApiQuery } from '@/lib/api-query';
import { queryKeys } from '@/lib/query-keys';
import { renderMarkdown } from '@/lib/render-markdown';
import { LineCommentsView } from './line-comments-view';
import { LockBanner } from './lock-banner';
import { CollaborativeEditor } from './collaborative-editor';
import { DocAnnotationLayer } from './doc-annotation-layer';
import { useQueryClient } from '@tanstack/react-query';
import Link from '@/components/app-link';
import { ReadinessControls, ReadinessBadge } from './readiness-controls';
import { AcceptanceCriteriaPanel } from './acceptance-criteria-panel';
import { SpecAdvisorPanel } from './spec-advisor-panel';
import { SpecQualityPanel } from './spec-quality-panel';
import { SpecStructurePanel } from './spec-structure-panel';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { MentionTextarea } from '@/components/mention-textarea';
import { RichTextEditor } from '@/components/rich-text-editor';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Avatar, AvatarFallback } from '@/components/ui/avatar';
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
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Save,
  History,
  Info,
  Eye,
  EyeOff,
  MoreHorizontal,
  Clock,
  FileText,
  Bold,
  Italic,
  Heading,
  List,
  ListOrdered,
  Code,
  Link as LinkIcon,
  RotateCcw,
  ChevronRight,
  Folder,
  Image,
  Lock,
  Globe,
  Unlock,
  Radio,
  Users,
  CheckCircle2,
  AlertCircle,
  MessageSquare,
  Send,
  ChevronDown,
  ChevronUp,
  Layers,
  Plus,
  Zap,
  Pencil,
  Trash2,
  AlertTriangle,
  X,
  Bot,
  Loader2,
  Upload,
  ScrollText,
} from 'lucide-react';
import { toast } from 'sonner';

// --- Types ---

interface User {
  id?: string;
  username: string;
  email?: string;
  avatarUrl?: string | null;
}

interface DocumentRevision {
  id: string;
  revisionNumber: number;
  editorId: string;
  editor: { username: string; avatarUrl?: string | null };
  title: string;
  content?: string;
  summary?: string;
  createdAt: string;
}

interface ReviewComment {
  id: string;
  body: string;
  section_ref?: string | null;
  author_username: string;
  resolved: boolean;
  created_at: string;
}

interface Review {
  id: string;
  document_id: string;
  issue_id?: string | null;
  reviewer_id: string;
  reviewer_username: string;
  status: string;
  body?: string | null;
  revision_number?: number | null;
  created_at: string;
  updated_at: string;
  comments: ReviewComment[];
}

interface DocComment {
  id: string;
  document_id?: string;
  review_id?: string | null;
  author_id?: string;
  body: string;
  section_ref?: string | null;
  author_username: string;
  resolved: boolean;
  revision_number?: number | null;
  line_start?: number | null;
  line_end?: number | null;
  parent_comment_id?: string | null;   // threading (atlas #599) → nested render
  created_at: string;
}

// Recursive nested (threaded) render of a general comment + its replies — mirrors the inbox / line
// comment threads so comments read as a conversation, not a flat list (atlas).
function GeneralCommentThread({ comment, depth, childrenOf, onToggleResolve, formatDate }: {
  comment: DocComment;
  depth: number;
  childrenOf: (parentId: string) => DocComment[];
  onToggleResolve: (id: string) => void;
  formatDate: (d: string) => string;
}) {
  const kids = childrenOf(comment.id);
  return (
    <div className={depth > 0 ? 'mt-2 border-l pl-3' : ''}>
      <div className={`rounded-md p-3 text-sm ${comment.resolved ? 'bg-muted/30 opacity-60' : 'bg-muted/50'}`}>
        <div className="flex items-center justify-between mb-1">
          <div className="flex items-center space-x-2">
            <Avatar className="h-5 w-5">
              <AvatarFallback className="text-[8px]">{comment.author_username.charAt(0).toUpperCase()}</AvatarFallback>
            </Avatar>
            <span className="font-medium text-xs">{comment.author_username}</span>
            {comment.section_ref && <Badge variant="outline" className="text-[10px]">{comment.section_ref}</Badge>}
            <span className="text-[10px] text-muted-foreground">{formatDate(comment.created_at)}</span>
          </div>
          <div className="flex items-center space-x-2">
            <Checkbox checked={comment.resolved} onCheckedChange={() => onToggleResolve(comment.id)} />
            <span className="text-[10px] text-muted-foreground">{comment.resolved ? 'Resolved' : 'Resolve'}</span>
          </div>
        </div>
        <p className="text-sm whitespace-pre-wrap">{comment.body}</p>
      </div>
      {kids.map((k) => (
        <GeneralCommentThread key={k.id} comment={k} depth={depth + 1}
          childrenOf={childrenOf} onToggleResolve={onToggleResolve} formatDate={formatDate} />
      ))}
    </div>
  );
}

interface DocumentData {
  id: string;
  title: string;
  folderId?: string | null;
  folderName?: string | null;
  author: { username: string; avatarUrl?: string | null };
  currentRevision: {
    id: string;
    revisionNumber: number;
    editorId: string;
    title: string;
    contentText: string;
    summary?: string;
    createdAt: string;
  };
  isLocked?: boolean;
  lockedByUsername?: string | null;
  lockedAt?: string | null;
  lockReason?: string | null;
  reviewStatus?: string | null;
  readiness?: string | null;
  workspaceId?: string | null;
  collaborationMode?: string | null; // 'async' (lock+revisions) | 'live' (real-time co-edit, #602)
  createdAt: string;
  updatedAt: string;
  revisions: DocumentRevision[];
}

interface DocumentEditorProps {
  document: DocumentData;
  owner: string;
  repo: string;
  user: User | null;
  fullWidth?: boolean;
  // Read-only viewer (atlas #447 follow-up): all spec actions live in the Builder, so this page
  // hides the action layer and offers only "Open in Builder". Lower-frequency admin (lock/scope/
  // revert) is command-driven, not surfaced here.
  readOnly?: boolean;
}

// --- Helpers ---

function formatDate(dateStr: string) {
  return new Date(dateStr).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

function formatDateTime(dateStr: string) {
  return new Date(dateStr).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function countWords(text: string) {
  return text
    .trim()
    .split(/\s+/)
    .filter((w) => w.length > 0).length;
}

// --- Toolbar Button ---

function ToolbarButton({
  icon: Icon,
  label,
  onClick,
  active,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  onClick: () => void;
  active?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label}
      className={`inline-flex items-center justify-center h-8 w-8 rounded-md text-sm transition-colors hover:bg-accent hover:text-accent-foreground ${
        active ? 'bg-accent text-accent-foreground' : 'text-muted-foreground'
      }`}
    >
      <Icon className="h-4 w-4" />
    </button>
  );
}

// --- Spec Section Types ---

interface SpecSectionFeedback {
  from?: string;
  comment: string;
  resolved: boolean;
}

interface SpecSection {
  id: string;
  title: string;
  content?: string;
  status: 'not_started' | 'in_progress' | 'implemented' | 'reviewed';
  assigned_agent?: string | null;
  issue_number?: number | null;
  linked_pr_url?: string | null;
  feedback: SpecSectionFeedback[];
  order_index?: number;
  created_at?: string;
  updated_at?: string;
}

interface GenerateIssuesResult {
  issues_created: number;
  issues: { number: number; title: string; section_id: string }[];
  message?: string;
}

// --- Status Config ---

const SECTION_STATUS_CONFIG: Record<string, { color: string; icon: string; label: string }> = {
  not_started: { color: '#94A3B8', icon: '\u2B1C', label: 'Not Started' },
  in_progress: { color: '#3B82F6', icon: '\uD83D\uDD04', label: 'In Progress' },
  implemented: { color: '#10B981', icon: '\u2705', label: 'Implemented' },
  reviewed: { color: '#8B5CF6', icon: '\uD83D\uDFE3', label: 'Reviewed' },
};

function SectionStatusBadge({ status }: { status: string }) {
  const config = SECTION_STATUS_CONFIG[status] || SECTION_STATUS_CONFIG.not_started;
  return (
    <Badge
      variant="outline"
      className="text-[11px] font-medium"
      style={{ borderColor: config.color, color: config.color }}
    >
      {config.icon} {config.label}
    </Badge>
  );
}

// --- Spec Sections Panel ---

function SpecSectionsPanel({
  owner,
  repo,
  docId,
  sections,
  onRefresh,
}: {
  owner: string;
  repo: string;
  docId: string;
  sections: SpecSection[];
  onRefresh: () => void;
}) {
  const [showAddDialog, setShowAddDialog] = useState(false);
  const [editingSection, setEditingSection] = useState<SpecSection | null>(null);
  const [expandedSections, setExpandedSections] = useState<Set<string>>(new Set());

  // Add section form state
  const [newTitle, setNewTitle] = useState('');
  const [newContent, setNewContent] = useState('');
  const [newAgent, setNewAgent] = useState('');
  const [isAddingSection, setIsAddingSection] = useState(false);

  // Add ADR (inline Architecture Decision Record section) state
  const [showAdrDialog, setShowAdrDialog] = useState(false);
  const [adrTitle, setAdrTitle] = useState('');
  const [isAddingAdr, setIsAddingAdr] = useState(false);

  // Edit section form state
  const [editTitle, setEditTitle] = useState('');
  const [editContent, setEditContent] = useState('');
  const [editStatus, setEditStatus] = useState<string>('not_started');
  const [editAgent, setEditAgent] = useState('');
  const [isUpdatingSection, setIsUpdatingSection] = useState(false);
  const [isDeletingSection, setIsDeletingSection] = useState(false);

  // Generate issues state
  const [isGeneratingIssues, setIsGeneratingIssues] = useState(false);
  const [generateResult, setGenerateResult] = useState<GenerateIssuesResult | null>(null);

  // The doc's implementing issues — candidates for AC-level attribution. Fetched once here
  // and passed to every section's AC panel (rather than N per-section fetches).
  const { data: candidateIssues } = useApiQuery<{ id: string; number: number; title: string }[]>(
    ['docs', 'linked-issues', owner, repo, docId],
    `/repos/${owner}/${repo}/documents/${docId}/issues`,
  );

  const basePath = `/repos/${owner}/${repo}/documents/${docId}/sections`;

  const toggleExpanded = (id: string) => {
    setExpandedSections((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  // Jump to a section from the index: expand it, then scroll it into view.
  const scrollToSection = (id: string) => {
    setExpandedSections((prev) => {
      const next = new Set(prev);
      next.add(id);
      return next;
    });
    requestAnimationFrame(() => {
      window.document
        .getElementById(`spec-section-${id}`)
        ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
  };

  const handleAddSection = async () => {
    if (!newTitle.trim()) return;
    setIsAddingSection(true);
    try {
      await apiFetch(basePath, {
        method: 'POST',
        body: JSON.stringify({
          title: newTitle.trim(),
          content: newContent.trim(),
          assigned_agent: newAgent.trim() || null,
        }),
      });
      setShowAddDialog(false);
      setNewTitle('');
      setNewContent('');
      setNewAgent('');
      onRefresh();
      toast.success('Section added');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to add section');
    } finally {
      setIsAddingSection(false);
    }
  };

  // Add an inline Architecture Decision Record as a numbered section (ADR-1, ADR-2, …). An ADR
  // may be decided at any time during a spec's life — including after it's LOCKED — so it goes
  // through a dedicated endpoint that is NOT lock-gated (the server auto-numbers + structures it).
  const handleAddADR = async () => {
    const title = adrTitle.trim();
    if (!title) return;
    setIsAddingAdr(true);
    try {
      const res = await apiFetch<{ title: string; adr_number: number }>(
        `/repos/${owner}/${repo}/documents/${docId}/adr-section`,
        { method: 'POST', body: JSON.stringify({ title }) },
      );
      setShowAdrDialog(false);
      setAdrTitle('');
      onRefresh();
      toast.success(`${res?.title || 'ADR'} added`);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to add ADR');
    } finally {
      setIsAddingAdr(false);
    }
  };

  const openEditSection = (section: SpecSection) => {
    setEditingSection(section);
    setEditTitle(section.title);
    setEditContent(section.content || '');
    setEditStatus(section.status);
    setEditAgent(section.assigned_agent || '');
  };

  const handleUpdateSection = async () => {
    if (!editingSection || !editTitle.trim()) return;
    setIsUpdatingSection(true);
    try {
      await apiFetch(`${basePath}/${editingSection.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          title: editTitle.trim(),
          content: editContent.trim(),
          status: editStatus,
          assigned_agent: editAgent.trim() || null,
        }),
      });
      setEditingSection(null);
      onRefresh();
      toast.success('Section updated');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to update section');
    } finally {
      setIsUpdatingSection(false);
    }
  };

  const handleDeleteSection = async (sectionId: string) => {
    setIsDeletingSection(true);
    try {
      await apiFetch(`${basePath}/${sectionId}`, { method: 'DELETE' });
      setEditingSection(null);
      onRefresh();
      toast.success('Section deleted');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to delete section');
    } finally {
      setIsDeletingSection(false);
    }
  };

  const handleGenerateIssues = async () => {
    setIsGeneratingIssues(true);
    setGenerateResult(null);
    try {
      const result = await apiFetch<GenerateIssuesResult>(
        `/repos/${owner}/${repo}/documents/${docId}/generate-issues`,
        { method: 'POST' }
      );
      setGenerateResult(result);
      onRefresh();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to generate issues');
    } finally {
      setIsGeneratingIssues(false);
    }
  };

  return (
    <div className="space-y-4 mt-6">
      <Separator />
      <div className="flex items-center justify-between">
        <h3 className="text-lg font-semibold flex items-center space-x-2">
          <Layers className="h-5 w-5" />
          <span>Spec Sections</span>
          {sections.length > 0 && (
            <Badge variant="secondary" className="text-xs ml-2">
              {sections.length}
            </Badge>
          )}
        </h3>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => setShowAddDialog(true)}>
            <Plus className="h-4 w-4 mr-1.5" />
            Add Section
          </Button>
          <Button variant="outline" size="sm" onClick={() => setShowAdrDialog(true)} title="Add an Architecture Decision Record section">
            <ScrollText className="h-4 w-4 mr-1.5" />
            Add ADR
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={handleGenerateIssues}
            disabled={isGeneratingIssues || sections.length === 0}
          >
            <Zap className="h-4 w-4 mr-1.5" />
            {isGeneratingIssues ? 'Generating...' : 'Generate Issues from Sections'}
          </Button>
        </div>
      </div>

      {/* Generate issues result */}
      {generateResult && (
        <div className="rounded-lg border border-green-300 bg-green-50 px-4 py-3 text-sm text-green-800 dark:border-green-700 dark:bg-green-950 dark:text-green-200">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Created {generateResult.issues_created} issue{generateResult.issues_created !== 1 ? 's' : ''}
                {generateResult.message ? ` - ${generateResult.message}` : ''}
              </span>
            </div>
            <Button variant="ghost" size="sm" className="h-6 w-6 p-0" onClick={() => setGenerateResult(null)}>
              <X className="h-3.5 w-3.5" />
            </Button>
          </div>
          {generateResult.issues.length > 0 && (
            <div className="mt-2 space-y-1 pl-6">
              {generateResult.issues.map((issue) => (
                <div key={issue.number} className="text-xs">
                  #{issue.number}: {issue.title}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Index — clickable jump-to-section list (rendered live from sections, so it never goes stale) */}
      {sections.length > 1 && (
        <div className="rounded-lg border bg-muted/30 px-4 py-3">
          <div className="flex items-center gap-2 mb-2">
            <List className="h-4 w-4 text-muted-foreground" />
            <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              Index
            </span>
          </div>
          <ol className="space-y-1">
            {sections.map((section, index) => (
              <li key={section.id}>
                <button
                  type="button"
                  onClick={() => scrollToSection(section.id)}
                  className="group flex w-full items-center gap-2 text-left text-sm"
                >
                  <span
                    className="h-5 w-5 rounded-full flex items-center justify-center shrink-0 text-[10px] font-bold text-white"
                    style={{
                      backgroundColor:
                        SECTION_STATUS_CONFIG[section.status]?.color || '#94A3B8',
                    }}
                  >
                    {index + 1}
                  </span>
                  <span className="truncate group-hover:text-primary group-hover:underline">
                    {section.title}
                  </span>
                </button>
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* Sections list */}
      {sections.length === 0 && (
        <p className="text-sm text-muted-foreground italic py-4">
          No spec sections yet. Add sections to break down the document into implementable parts.
        </p>
      )}

      {sections.map((section, index) => {
        const unresolvedFeedback = section.feedback.filter((f) => !f.resolved);
        const isExpanded = expandedSections.has(section.id);

        return (
          <Card key={section.id} id={`spec-section-${section.id}`} className="scroll-mt-20">
            <CardContent className="pt-4 pb-3">
              {/* Section header */}
              <div
                className="flex items-start justify-between cursor-pointer"
                onClick={() => toggleExpanded(section.id)}
              >
                <div className="flex items-start gap-3 flex-1 min-w-0">
                  <div
                    className="h-6 w-6 rounded-full flex items-center justify-center shrink-0 mt-0.5 text-[10px] font-bold text-white"
                    style={{
                      backgroundColor:
                        SECTION_STATUS_CONFIG[section.status]?.color || '#94A3B8',
                    }}
                  >
                    {index + 1}
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-medium text-sm">{section.title}</span>
                      <SectionStatusBadge status={section.status} />
                    </div>
                    <div className="flex flex-wrap items-center gap-3 mt-1.5 text-xs text-muted-foreground">
                      {section.assigned_agent ? (
                        <span className="flex items-center gap-1">
                          <Bot className="h-3 w-3" />
                          {section.assigned_agent}
                        </span>
                      ) : (
                        <span className="flex items-center gap-1">
                          <Bot className="h-3 w-3" />
                          &mdash;
                        </span>
                      )}
                      <span>
                        Issue: {section.issue_number ? `#${section.issue_number}` : '\u2014'}
                      </span>
                      <span>
                        PR:{' '}
                        {section.linked_pr_url ? (
                          <a
                            href={section.linked_pr_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-primary underline"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {section.linked_pr_url}
                          </a>
                        ) : (
                          '\u2014'
                        )}
                      </span>
                      <span>
                        Feedback: {unresolvedFeedback.length} unresolved
                      </span>
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1 shrink-0 ml-2">
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-7 w-7 p-0"
                    onClick={(e) => {
                      e.stopPropagation();
                      openEditSection(section);
                    }}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                  {isExpanded ? (
                    <ChevronUp className="h-4 w-4 text-muted-foreground" />
                  ) : (
                    <ChevronDown className="h-4 w-4 text-muted-foreground" />
                  )}
                </div>
              </div>

              {/* Expanded content */}
              {isExpanded && (
                <div className="mt-3 pl-9 space-y-3">
                  {section.content && (
                    <div className="text-sm bg-muted/30 rounded-md p-3">
                      <pre className="whitespace-pre-wrap font-mono text-xs">
                        {section.content}
                      </pre>
                    </div>
                  )}
                  {/* Feedback list */}
                  {unresolvedFeedback.length > 0 && (
                    <div className="space-y-1.5">
                      <span className="text-xs font-medium text-muted-foreground">
                        Unresolved Feedback
                      </span>
                      {unresolvedFeedback.map((fb, i) => (
                        <div
                          key={i}
                          className="flex items-start gap-1.5 text-xs text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-950/50 rounded p-2"
                        >
                          <AlertTriangle className="h-3 w-3 mt-0.5 shrink-0" />
                          <span>{fb.comment}</span>
                        </div>
                      ))}
                    </div>
                  )}
                  {/* Acceptance criteria (the readiness gate requires these) */}
                  <AcceptanceCriteriaPanel
                    owner={owner}
                    repo={repo}
                    docId={docId}
                    sectionId={section.id}
                    sectionIssueNumber={section.issue_number ?? null}
                    candidateIssues={candidateIssues ?? []}
                  />
                </div>
              )}
            </CardContent>
          </Card>
        );
      })}

      {/* Add Section Dialog */}
      <Dialog open={showAddDialog} onOpenChange={setShowAddDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add Spec Section</DialogTitle>
            <DialogDescription>
              Add a new section to break down the spec into implementable parts.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label htmlFor="section-title" className="text-sm font-medium">
                Title
              </Label>
              <Input
                id="section-title"
                placeholder="e.g., OAuth2 Integration"
                value={newTitle}
                onChange={(e) => setNewTitle(e.target.value)}
                autoFocus
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="section-content" className="text-sm font-medium">
                Content (optional)
              </Label>
              <Textarea
                id="section-content"
                placeholder="Describe what this section covers..."
                value={newContent}
                onChange={(e) => setNewContent(e.target.value)}
                rows={4}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="section-agent" className="text-sm font-medium">
                Agent Assignment (optional)
              </Label>
              <Input
                id="section-agent"
                placeholder="e.g., claude-frontend"
                value={newAgent}
                onChange={(e) => setNewAgent(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setShowAddDialog(false);
                setNewTitle('');
                setNewContent('');
                setNewAgent('');
              }}
            >
              Cancel
            </Button>
            <Button
              onClick={handleAddSection}
              disabled={isAddingSection || !newTitle.trim()}
            >
              <Plus className="h-4 w-4 mr-1.5" />
              {isAddingSection ? 'Adding...' : 'Add Section'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Add ADR Dialog — inserts a numbered ADR section with the canonical structure */}
      <Dialog open={showAdrDialog} onOpenChange={setShowAdrDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add Architecture Decision Record</DialogTitle>
            <DialogDescription>
              Adds a numbered ADR section (Status · Context · Decision · Consequences · Alternatives)
              to this document. Fill in the fields inline after it&apos;s added.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-2 py-2">
            <Label htmlFor="adr-title" className="text-sm font-medium">Decision title</Label>
            <Input
              id="adr-title"
              placeholder="e.g., Use event sourcing for orders"
              value={adrTitle}
              onChange={(e) => setAdrTitle(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); handleAddADR(); } }}
              autoFocus
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowAdrDialog(false)} disabled={isAddingAdr}>
              Cancel
            </Button>
            <Button onClick={handleAddADR} disabled={isAddingAdr || !adrTitle.trim()}>
              {isAddingAdr ? 'Adding…' : 'Add ADR'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit Section Dialog */}
      <Dialog
        open={editingSection !== null}
        onOpenChange={(open) => {
          if (!open) setEditingSection(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit Section</DialogTitle>
            <DialogDescription>
              Update the section details, status, and agent assignment.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label htmlFor="edit-section-title" className="text-sm font-medium">
                Title
              </Label>
              <Input
                id="edit-section-title"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="edit-section-content" className="text-sm font-medium">
                Content
              </Label>
              <Textarea
                id="edit-section-content"
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                rows={4}
              />
            </div>
            <div className="space-y-3">
              <Label className="text-sm font-medium">Status</Label>
              <RadioGroup value={editStatus} onValueChange={setEditStatus}>
                {Object.entries(SECTION_STATUS_CONFIG).map(([key, config]) => (
                  <div key={key} className="flex items-center space-x-2">
                    <RadioGroupItem value={key} id={`status-${key}`} />
                    <Label
                      htmlFor={`status-${key}`}
                      className="flex items-center space-x-2 cursor-pointer"
                    >
                      <span
                        className="inline-block w-2.5 h-2.5 rounded-full"
                        style={{ backgroundColor: config.color }}
                      />
                      <span>{config.label}</span>
                    </Label>
                  </div>
                ))}
              </RadioGroup>
            </div>
            <div className="space-y-2">
              <Label htmlFor="edit-section-agent" className="text-sm font-medium">
                Agent Assignment
              </Label>
              <Input
                id="edit-section-agent"
                placeholder="e.g., claude-frontend"
                value={editAgent}
                onChange={(e) => setEditAgent(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <div className="flex items-center justify-between w-full">
              <Button
                variant="destructive"
                size="sm"
                onClick={() => editingSection && handleDeleteSection(editingSection.id)}
                disabled={isDeletingSection}
              >
                <Trash2 className="h-4 w-4 mr-1.5" />
                {isDeletingSection ? 'Deleting...' : 'Delete'}
              </Button>
              <div className="flex items-center gap-2">
                <Button variant="outline" onClick={() => setEditingSection(null)}>
                  Cancel
                </Button>
                <Button
                  onClick={handleUpdateSection}
                  disabled={isUpdatingSection || !editTitle.trim()}
                >
                  <Save className="h-4 w-4 mr-1.5" />
                  {isUpdatingSection ? 'Saving...' : 'Save Changes'}
                </Button>
              </div>
            </div>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

// --- Line diff (LCS) for the revision compare view ---

type DiffLine = { type: 'same' | 'add' | 'del'; text: string };

function lineDiff(oldText: string, newText: string): DiffLine[] {
  const a = (oldText || '').split('\n');
  const b = (newText || '').split('\n');
  const n = a.length, m = b.length;
  // LCS length table.
  const lcs: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ type: 'same', text: a[i] }); i++; j++; }
    else if (lcs[i + 1][j] >= lcs[i][j + 1]) { out.push({ type: 'del', text: a[i] }); i++; }
    else { out.push({ type: 'add', text: b[j] }); j++; }
  }
  while (i < n) out.push({ type: 'del', text: a[i++] });
  while (j < m) out.push({ type: 'add', text: b[j++] });
  return out;
}

// --- Document Editor ---

export function DocumentEditor({ document, owner, repo, user, fullWidth, readOnly = false }: DocumentEditorProps) {
  const [title, setTitle] = useState(document.currentRevision.title);
  const [content, setContent] = useState(document.currentRevision.contentText);
  const [isEditing, setIsEditing] = useState(false);
  const [showPreview, setShowPreview] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [lastSaved, setLastSaved] = useState<Date | null>(null);
  const [isDirty, setIsDirty] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [showSaveDialog, setShowSaveDialog] = useState(false);
  const [saveMessage, setSaveMessage] = useState('');
  const [viewingRevision, setViewingRevision] = useState<DocumentRevision | null>(null);
  const [viewRevContent, setViewRevContent] = useState<string | null>(null);
  const [viewRevLoading, setViewRevLoading] = useState(false);
  const [diffMode, setDiffMode] = useState(false);
  const [isLocked, setIsLocked] = useState(document.isLocked ?? false);
  const [workspaceScoped, setWorkspaceScoped] = useState(!!document.workspaceId);
  const [scopeBusy, setScopeBusy] = useState(false);
  const [lockedByUsername, setLockedByUsername] = useState(document.lockedByUsername ?? null);
  const [lockReason, setLockReason] = useState(document.lockReason ?? null);
  const [showLockDialog, setShowLockDialog] = useState(false);
  const [showUnlockDialog, setShowUnlockDialog] = useState(false);
  // Collaboration mode (atlas #602): 'async' = single-writer lock + revisions; 'live' = real-time
  // co-editing (Yjs/Hocuspocus). Per-doc toggle; async stays the default.
  const [collaborationMode, setCollaborationMode] = useState(document.collaborationMode ?? 'async');
  const [collabModeBusy, setCollabModeBusy] = useState(false);

  // Keep the lock UI in sync with server truth when the document prop refetches (e.g. running the
  // planner hard-locks the spec from the Plan dialog). The editor's key is the revision id, which
  // does not change on lock, so it never remounts — this mirrors the fresh lock state into state.
  useEffect(() => {
    setIsLocked(document.isLocked ?? false);
    setLockedByUsername(document.lockedByUsername ?? null);
    setLockReason(document.lockReason ?? null);
  }, [document.isLocked, document.lockedByUsername, document.lockReason]);

  useEffect(() => {
    setCollaborationMode(document.collaborationMode ?? 'async');
  }, [document.collaborationMode]);

  // Flip a doc between single-writer (async) and real-time (live) co-editing (#602).
  const toggleCollaborationMode = async () => {
    const next = collaborationMode === 'live' ? 'async' : 'live';
    setCollabModeBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ collaboration_mode: next }),
      });
      setCollaborationMode(next);
      queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, document.id) });
      toast.success(next === 'live' ? 'Real-time co-editing on' : 'Switched to single-writer editing');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Failed to switch mode');
    } finally {
      setCollabModeBusy(false);
    }
  };

  // Deep-link: /docs/<id>?history=1 opens the version-history panel on load — used by the Spec
  // Board's row ⋯ menu ("Version history") to jump straight into a spec's revisions.
  useEffect(() => {
    try {
      if (new URLSearchParams(window.location.search).get('history') === '1') setShowHistory(true);
    } catch { /* ignore */ }
  }, []);

  // Resolve [[Title]] wiki-links rendered by renderMarkdown as <a data-spec-link="Title">: look
  // each title up in the repo's documents and set the anchor's href (or leave it plain if there's
  // no such spec). Runs after each render so freshly-rendered preview/read-only bodies get linked.
  const { data: docsForLinks } = useApiQuery<{ documents: { id: string; title: string }[] }>(
    ['docs', 'list', owner, repo],
    `/repos/${owner}/${repo}/documents`,
  );
  // Authored glossary definitions (atlas #642) — a [[X]] that names a defined term renders as a term
  // chip (definition on hover) and WINS over the spec cross-link; otherwise the spec resolution runs.
  const { data: termDefs } = useApiQuery<{ terms: { label: string; definition: string; status: string }[] }>(
    ['graph', 'terms', owner, repo],
    `/repos/${owner}/${repo}/graph/terms`,
  );
  useEffect(() => {
    const map = new Map<string, string>();
    for (const d of docsForLinks?.documents ?? []) {
      const t = (d.title || '').trim().toLowerCase();
      if (t && !map.has(t)) map.set(t, d.id);
    }
    const terms = new Map<string, string>();
    for (const t of termDefs?.terms ?? []) {
      const k = (t.label || '').trim().toLowerCase();
      if (k && !terms.has(k)) terms.set(k, t.definition);
    }
    window.document.querySelectorAll<HTMLAnchorElement>('a[data-spec-link]').forEach((el) => {
      const key = (el.getAttribute('data-spec-link') || '').trim();
      const def = terms.get(key.toLowerCase());
      if (def) {                                   // a defined term wins over the spec cross-link
        el.removeAttribute('href');
        el.classList.remove('underline', 'text-muted-foreground');
        el.classList.add('text-primary', 'border-b', 'border-dotted', 'cursor-help');
        el.setAttribute('data-term', '1');
        el.setAttribute('title', def);
        return;
      }
      const id = map.get(key.toLowerCase());
      if (id) {
        el.setAttribute('href', `/${owner}/${repo}/docs/${id}`);
        el.classList.add('text-primary'); el.classList.remove('text-muted-foreground');
        el.removeAttribute('title');
      } else {
        el.removeAttribute('href');
        el.classList.remove('text-primary'); el.classList.add('text-muted-foreground');
        el.setAttribute('title', `No spec titled “${key}”`);
      }
    });
  }, [content, viewRevContent, docsForLinks, termDefs, owner, repo]);
  const [lockReasonInput, setLockReasonInput] = useState('');
  const [unlockReasonInput, setUnlockReasonInput] = useState('');
  const [isLocking, setIsLocking] = useState(false);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const importInputRef = useRef<HTMLInputElement>(null);
  // When importing a .md into a non-empty doc, hold the file until the user picks
  // append vs replace.
  const [importPending, setImportPending] = useState<{ name: string; text: string } | null>(null);

  // Fetch the full content of the revision being viewed (the summaries list omits it), so
  // the View dialog can render it and diff it against the current content.
  useEffect(() => {
    if (!viewingRevision) { setViewRevContent(null); setDiffMode(false); return; }
    if (viewingRevision.revisionNumber === document.currentRevision.revisionNumber) {
      setViewRevContent(content);
      return;
    }
    let cancelled = false;
    setViewRevLoading(true);
    apiFetch<any>(`/repos/${owner}/${repo}/documents/${document.id}/revisions/${viewingRevision.id}`)
      .then((r) => { if (!cancelled) setViewRevContent(r.content_text ?? r.content ?? ''); })
      .catch(() => { if (!cancelled) setViewRevContent(''); })
      .finally(() => { if (!cancelled) setViewRevLoading(false); });
    return () => { cancelled = true; };
  }, [viewingRevision, owner, repo, document.id, document.currentRevision.revisionNumber, content]);

  // Review workflow state
  const [reviewStatus, setReviewStatus] = useState(document.reviewStatus ?? null);
  // Reviews / comments / sections via TanStack Query (the single data layer).
  // apiFetch stays the transport; fetchX are invalidation thunks so the existing
  // post-mutation refresh call sites keep working unchanged.
  const queryClient = useQueryClient();
  const { data: reviewsData } = useApiQuery<Review[]>(
    queryKeys.docs.reviews(owner, repo, document.id),
    `/repos/${owner}/${repo}/documents/${document.id}/reviews`,
  );
  const reviews = reviewsData ?? [];
  const fetchReviews = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.docs.reviews(owner, repo, document.id) });

  const { data: commentsData } = useApiQuery<DocComment[]>(
    queryKeys.docs.comments(owner, repo, document.id),
    `/repos/${owner}/${repo}/documents/${document.id}/comments`,
  );
  const docComments = commentsData ?? [];
  const fetchComments = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.docs.comments(owner, repo, document.id) });
  const [showRequestReviewDialog, setShowRequestReviewDialog] = useState(false);
  const [showSubmitReviewDialog, setShowSubmitReviewDialog] = useState(false);
  const [showAddCommentDialog, setShowAddCommentDialog] = useState(false);
  const [showReviewPanel, setShowReviewPanel] = useState(false);
  const [reviewerUsernamesInput, setReviewerUsernamesInput] = useState('');
  const [requestReviewMessage, setRequestReviewMessage] = useState('');
  const [isRequestingReview, setIsRequestingReview] = useState(false);
  const [reviewBody, setReviewBody] = useState('');
  const [reviewDecision, setReviewDecision] = useState<'approved' | 'changes_requested'>('approved');
  const [isSubmittingReview, setIsSubmittingReview] = useState(false);
  const [commentBody, setCommentBody] = useState('');
  const [lineReview, setLineReview] = useState(false);  // GitHub-style line-comment view (#254)
  // Open the inline (GitHub-style) line-review automatically when this spec already has
  // line-anchored review comments, so they render AT their lines instead of only in the list
  // below. Fires once when such comments load; the user can still toggle back to the rendered view.
  const hasLineComments = docComments.some((c) => c.line_start != null);
  useEffect(() => {
    if (hasLineComments) setLineReview(true);
  }, [hasLineComments]);
  const [commentSectionRef, setCommentSectionRef] = useState('');
  const [isAddingComment, setIsAddingComment] = useState(false);

  // Spec sections state
  const [showSectionsPanel, setShowSectionsPanel] = useState(false);
  const [showInfo, setShowInfo] = useState(false);
  const [sendingToAgents, setSendingToAgents] = useState(false);
  const [sentToAgents, setSentToAgents] = useState(false);
  const { data: sectionsData } = useApiQuery<SpecSection[]>(
    queryKeys.docs.sections(owner, repo, document.id),
    `/repos/${owner}/${repo}/documents/${document.id}/sections`,
  );
  const specSections = sectionsData ?? [];
  const fetchSections = () =>
    queryClient.invalidateQueries({ queryKey: queryKeys.docs.sections(owner, repo, document.id) });

  const wordCount = countWords(content);

  // Keyboard shortcut: Cmd+S / Ctrl+S
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key === 's') {
        e.preventDefault();
        if (isEditing && isDirty) {
          setShowSaveDialog(true);
        }
      }
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isEditing, isDirty]);

  // Auto-save draft to localStorage
  useEffect(() => {
    if (!isDirty) return;
    const timer = setTimeout(() => {
      localStorage.setItem(
        `doc_${document.id}_draft`,
        JSON.stringify({ title, content, timestamp: new Date().toISOString() })
      );
    }, 2000);
    return () => clearTimeout(timer);
  }, [title, content, isDirty, document.id]);

  // --- Toolbar actions ---
  const insertMarkdown = useCallback(
    (before: string, after: string = '') => {
      const el = textareaRef.current;
      if (!el) return;
      const start = el.selectionStart;
      const end = el.selectionEnd;
      const selected = content.substring(start, end);
      const newText =
        content.substring(0, start) +
        before +
        (selected || 'text') +
        after +
        content.substring(end);
      setContent(newText);
      setIsDirty(true);
      // Reset cursor
      requestAnimationFrame(() => {
        el.focus();
        const cursorPos = start + before.length + (selected || 'text').length + after.length;
        el.setSelectionRange(cursorPos, cursorPos);
      });
    },
    [content]
  );

  // --- Import a Markdown file into the editor ---
  const handleImportMarkdown = useCallback(
    (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      // Clear the input so selecting the same file again still fires onChange.
      e.target.value = '';
      if (!file) return;

      // The editor holds the whole document in memory as a string; guard against
      // pathologically large files rather than freezing the tab.
      const MAX_BYTES = 2 * 1024 * 1024; // 2 MB
      if (file.size > MAX_BYTES) {
        toast.error('File is too large to import (max 2 MB)');
        return;
      }

      const reader = new FileReader();
      reader.onload = () => {
        const text = typeof reader.result === 'string' ? reader.result : '';
        if (content.trim().length > 0) {
          // Doc already has content — let the user choose append vs replace.
          // Save writes a new revision either way, so the current text stays in history.
          setImportPending({ name: file.name, text });
        } else {
          setContent(text);
          setIsDirty(true);
          toast.success(`Imported "${file.name}". Review, then Save.`);
        }
      };
      reader.onerror = () => toast.error('Could not read that file');
      reader.readAsText(file);
    },
    [content]
  );

  const applyImport = useCallback(
    (mode: 'append' | 'replace') => {
      if (!importPending) return;
      const { name, text } = importPending;
      const next =
        mode === 'append' ? `${content.replace(/\s+$/, '')}\n\n${text}` : text;
      setContent(next);
      setIsDirty(true);
      setImportPending(null);
      toast.success(
        `Imported "${name}" (${mode === 'append' ? 'appended' : 'replaced'}). Review, then Save.`
      );
    },
    [content, importPending]
  );

  const toolbarActions = [
    { icon: Bold, label: 'Bold', action: () => insertMarkdown('**', '**') },
    { icon: Italic, label: 'Italic', action: () => insertMarkdown('*', '*') },
    { icon: Heading, label: 'Heading', action: () => insertMarkdown('## ', '') },
    { icon: List, label: 'Bullet List', action: () => insertMarkdown('- ', '') },
    { icon: ListOrdered, label: 'Numbered List', action: () => insertMarkdown('1. ', '') },
    { icon: Code, label: 'Code', action: () => insertMarkdown('`', '`') },
    { icon: LinkIcon, label: 'Link', action: () => insertMarkdown('[', '](url)') },
    { icon: Image, label: 'Image', action: () => insertMarkdown('![alt](', ')') },
  ];

  // --- Save ---
  const handleConfirmSave = async () => {
    setIsSaving(true);
    setShowSaveDialog(false);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/revisions`, {
        method: 'POST',
        body: JSON.stringify({
          title,
          // content is markdown (from the rich-text editor); store rendered HTML and
          // the markdown source rather than raw markdown masquerading as HTML.
          content_json: { type: 'doc', format: 'markdown', source: content },
          content_html: renderMarkdown(content),
          content_text: content,
          summary: saveMessage || 'Updated via editor',
        }),
      });
      setLastSaved(new Date());
      setIsDirty(false);
      setSaveMessage('');
      localStorage.removeItem(`doc_${document.id}_draft`);
      // Refresh the document query so the parent page reflects the new revision.
      queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, document.id) });
      toast.success('Document saved');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Save failed');
    } finally {
      setIsSaving(false);
    }
  };

  // --- Revert ---
  const handleRevert = async (revision: DocumentRevision) => {
    try {
      // Server creates a NEW revision with the target revision's content and
      // enforces the locked-document (423) guard.
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/revert`, {
        method: 'POST',
        body: JSON.stringify({ revision_number: revision.revisionNumber }),
      });
      // Reflect the reverted content locally; it is now persisted, so not dirty.
      if (revision.content) {
        setContent(revision.content);
        setTitle(revision.title);
      }
      setIsDirty(false);
      setViewingRevision(null);
      setShowHistory(false);
      // Refresh so the current-revision badge and history list update.
      queryClient.invalidateQueries({ queryKey: queryKeys.docs.detail(owner, repo, document.id) });
      toast.success('Reverted to v' + revision.revisionNumber);
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Revert failed');
    }
  };

  // --- Lock ---
  const handleToggleScope = async () => {
    if (scopeBusy) return;
    const next = workspaceScoped ? 'repo' : 'workspace';
    setScopeBusy(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/scope`, {
        method: 'POST',
        body: JSON.stringify({ scope: next }),
      });
      setWorkspaceScoped(next === 'workspace');
      toast.success('Scope updated');
    } catch (err: any) {
      toast.error(err instanceof Error ? err.message : 'Could not change scope');
    } finally {
      setScopeBusy(false);
    }
  };

  const handleLock = async () => {
    setIsLocking(true);
    try {
      const result = await apiFetch<{ status: string; locked_by: string; locked_at: string }>(
        `/repos/${owner}/${repo}/documents/${document.id}/lock`,
        {
          method: 'POST',
          body: JSON.stringify({ reason: lockReasonInput || null }),
        }
      );
      setIsLocked(true);
      setLockedByUsername(result.locked_by);
      setLockReason(lockReasonInput || null);
      setIsEditing(false);
      setShowLockDialog(false);
      setLockReasonInput('');
      queryClient.invalidateQueries({ queryKey: queryKeys.docs.lock(owner, repo, document.id) });
      toast.success('Document locked');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Lock failed');
    } finally {
      setIsLocking(false);
    }
  };

  // --- Unlock ---
  const handleUnlock = async () => {
    setIsLocking(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/unlock`, {
        method: 'POST',
        body: JSON.stringify({ reason: unlockReasonInput || null }),
      });
      setIsLocked(false);
      setLockedByUsername(null);
      setLockReason(null);
      setShowUnlockDialog(false);
      setUnlockReasonInput('');
      queryClient.invalidateQueries({ queryKey: queryKeys.docs.lock(owner, repo, document.id) });
      toast.success('Document unlocked');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Unlock failed');
    } finally {
      setIsLocking(false);
    }
  };

  // --- Request Review ---
  const handleRequestReview = async () => {
    setIsRequestingReview(true);
    try {
      const usernames = reviewerUsernamesInput
        .split(',')
        .map((u) => u.trim())
        .filter((u) => u.length > 0);
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/request-review`, {
        method: 'POST',
        body: JSON.stringify({
          reviewer_usernames: usernames,
          message: requestReviewMessage || null,
        }),
      });
      setReviewStatus('pending_review');
      setShowRequestReviewDialog(false);
      setReviewerUsernamesInput('');
      setRequestReviewMessage('');
      fetchReviews();
      toast.success('Review requested');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Request review failed');
    } finally {
      setIsRequestingReview(false);
    }
  };

  // --- Submit Review ---
  const handleSubmitReview = async () => {
    setIsSubmittingReview(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/reviews`, {
        method: 'POST',
        body: JSON.stringify({
          status: reviewDecision,
          body: reviewBody || null,
          revision_number: document.currentRevision.revisionNumber,
        }),
      });
      if (reviewDecision === 'approved') {
        setReviewStatus('approved');
      } else {
        setReviewStatus('changes_requested');
      }
      setShowSubmitReviewDialog(false);
      setReviewBody('');
      setReviewDecision('approved');
      fetchReviews();
      toast.success('Review submitted');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Submit review failed');
    } finally {
      setIsSubmittingReview(false);
    }
  };

  // --- Add Comment ---
  const handleAddComment = async () => {
    setIsAddingComment(true);
    try {
      await apiFetch(`/repos/${owner}/${repo}/documents/${document.id}/comments`, {
        method: 'POST',
        body: JSON.stringify({
          body: commentBody,
          section_ref: commentSectionRef || null,
          revision_number: document.currentRevision.revisionNumber,
        }),
      });
      setShowAddCommentDialog(false);
      setCommentBody('');
      setCommentSectionRef('');
      fetchComments();
      toast.success('Comment added');
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Add comment failed');
    } finally {
      setIsAddingComment(false);
    }
  };

  // --- Toggle resolve comment ---
  const handleToggleResolve = async (commentId: string) => {
    try {
      const result = await apiFetch<{ resolved: boolean }>(
        `/repos/${owner}/${repo}/documents/${document.id}/comments/${commentId}/resolve`,
        { method: 'PATCH' }
      );
      // Refetch comments (and reviews, since comments may be nested under reviews).
      fetchComments();
      fetchReviews();
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Toggle resolve failed');
    }
  };

  return (
    <div className={fullWidth ? 'w-full px-5 py-5' : 'container mx-auto px-4 py-6'}>
      <div className="flex gap-6">
        {/* Main editor area */}
        <div className="flex-1 min-w-0 space-y-4">
          {/* Reviewer prompt — shown when the current user has a pending review on this doc */}
          {user && reviews.some((r) => r.reviewer_username === user.username && r.status === 'pending') && (
            <div className="rounded-md border border-amber-300 bg-amber-50 dark:bg-amber-950/40 p-3 flex items-center justify-between gap-3">
              <div className="text-sm">
                <span className="font-medium text-amber-800 dark:text-amber-200">You've been asked to review this document.</span>
                <span className="text-amber-700 dark:text-amber-300"> Read it, leave comments, then submit your review.</span>
              </div>
              <div className="flex items-center gap-2 shrink-0">
                {readOnly ? (
                  <Button asChild size="sm">
                    <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${document.id}`}>
                      <Send className="h-4 w-4 mr-1.5" /> Review in Builder
                    </Link>
                  </Button>
                ) : (
                  <>
                    <Button size="sm" variant="outline" onClick={() => setShowAddCommentDialog(true)}>
                      <MessageSquare className="h-4 w-4 mr-1.5" />
                      Comment
                    </Button>
                    <Button size="sm" onClick={() => setShowSubmitReviewDialog(true)}>
                      <CheckCircle2 className="h-4 w-4 mr-1.5" />
                      Submit Review
                    </Button>
                  </>
                )}
              </div>
            </div>
          )}
          {/* Top bar */}
          <div className="flex items-center justify-between">
            <div className="flex items-center space-x-2 text-sm text-muted-foreground">
              {document.folderName && (
                <>
                  <Folder className="h-3.5 w-3.5" />
                  <span>{document.folderName}</span>
                  <ChevronRight className="h-3.5 w-3.5" />
                </>
              )}
              <FileText className="h-3.5 w-3.5" />
              <span className="text-foreground font-medium">{document.title}</span>
            </div>
            <div className="flex flex-wrap items-center justify-end gap-2">
              {/* Actions live in the Builder now (atlas #447 follow-up); this page is a read-only
                  viewer. The only action offered here is jumping to the Builder to act on the spec. */}
              {readOnly ? (
                <Button asChild size="sm" variant="outline">
                  <Link href={`/builder?owner=${owner}&repo=${repo}&doc=${document.id}`}>
                    <Send className="h-4 w-4 mr-1.5" /> Open in Builder
                  </Link>
                </Button>
              ) : (
              <>
              {/* Send to Agents — visible when locked and has sections */}
              {isLocked && specSections.length > 0 && !sentToAgents && (
                <Button
                  size="sm"
                  variant="default"
                  className="bg-green-600 hover:bg-green-700"
                  disabled={sendingToAgents}
                  onClick={async () => {
                    setSendingToAgents(true);
                    try {
                      // Step 1: Sync sections to Beads
                      const syncResult = await apiFetch<any>(
                        `/repos/${owner}/${repo}/tasks/sync-sections`,
                        {
                          method: 'POST',
                          body: JSON.stringify({ document_id: document.id }),
                        }
                      );

                      // Step 2: Generate issues from sections (links beads to our issues)
                      await apiFetch<any>(
                        `/repos/${owner}/${repo}/documents/${document.id}/generate-issues`,
                        { method: 'POST' }
                      );

                      setSentToAgents(true);
                      toast.success(
                        `✅ Sent to agents!\n\n${syncResult.synced || 0} sections synced to Tasks.\nAgents can now pick up work via bd ready.`
                      );
                    } catch (err: any) {
                      toast.error(err instanceof Error ? err.message : 'Failed to send to agents');
                    } finally {
                      setSendingToAgents(false);
                    }
                  }}
                >
                  {sendingToAgents ? (
                    <Loader2 className="h-4 w-4 mr-1.5 animate-spin" />
                  ) : (
                    <Bot className="h-4 w-4 mr-1.5" />
                  )}
                  Send to Agents
                </Button>
              )}
              {sentToAgents && (
                <Badge className="bg-green-100 text-green-700 border-green-200">
                  <CheckCircle2 className="h-3 w-3 mr-1" />
                  Sent to Agents
                </Badge>
              )}
              {isEditing && (
                <Button
                  size="sm"
                  onClick={() => setShowSaveDialog(true)}
                  disabled={!isDirty || isSaving}
                >
                  <Save className="h-4 w-4 mr-1.5" />
                  {isSaving ? 'Saving...' : 'Save'}
                  <kbd className="hidden sm:inline-flex ml-2 h-5 items-center rounded border bg-muted px-1.5 text-[10px] font-mono text-muted-foreground">
                    {typeof navigator !== 'undefined' && /Mac/.test(navigator.userAgent)
                      ? '\u2318S'
                      : 'Ctrl+S'}
                  </kbd>
                </Button>
              )}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="outline" size="sm">
                    <Users className="h-4 w-4 mr-1.5" />
                    Review
                    <ChevronDown className="h-4 w-4 ml-1" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setShowRequestReviewDialog(true)}>
                    <Users className="h-4 w-4 mr-2" /> Request review
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setShowSubmitReviewDialog(true)}>
                    <CheckCircle2 className="h-4 w-4 mr-2" /> Submit review
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setShowAddCommentDialog(true)}>
                    <MessageSquare className="h-4 w-4 mr-2" /> Add comment
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => setShowReviewPanel((v) => !v)}>
                    {showReviewPanel ? <ChevronUp className="h-4 w-4 mr-2" /> : <ChevronDown className="h-4 w-4 mr-2" />}
                    {showReviewPanel ? 'Hide reviews' : `Show reviews${reviews.length > 0 ? ` (${reviews.length})` : ''}`}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="sm" className="h-9 w-9 p-0">
                    <MoreHorizontal className="h-4 w-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem onClick={() => setShowSectionsPanel((v) => !v)}>
                    <Layers className="h-4 w-4 mr-2" /> Sections{specSections.length > 0 ? ` (${specSections.length})` : ''}
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => setShowInfo((v) => !v)}>
                    <Info className="h-4 w-4 mr-2" /> Info
                  </DropdownMenuItem>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => setShowHistory(true)}>
                    <History className="h-4 w-4 mr-2" /> Version history
                  </DropdownMenuItem>
                  {!isLocked ? (
                    <DropdownMenuItem onClick={() => setShowLockDialog(true)}>
                      <Lock className="h-4 w-4 mr-2" /> Lock
                    </DropdownMenuItem>
                  ) : (
                    <DropdownMenuItem onClick={() => setShowUnlockDialog(true)}>
                      <Unlock className="h-4 w-4 mr-2" /> Unlock
                    </DropdownMenuItem>
                  )}
                  <DropdownMenuItem onClick={handleToggleScope} disabled={scopeBusy}>
                    <Globe className="h-4 w-4 mr-2" /> {workspaceScoped ? 'Make repo-only' : 'Promote to workspace'}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
              </>
              )}
            </div>
          </div>

          {/* Spec readiness gate — badge, contextual transition actions, and the human-accountability
              locked banner. Read-only viewer shows just the badge; transitions live in the Builder. */}
          {readOnly ? (
            <div><ReadinessBadge readiness={document.readiness} /></div>
          ) : (
          <ReadinessControls
            owner={owner}
            repo={repo}
            docId={document.id}
            readiness={document.readiness}
            isLocked={document.isLocked}
            lockedByUsername={document.lockedByUsername}
            lockReason={document.lockReason}
            issueNumber={
              specSections.find((s) => s.issue_number != null)?.issue_number ?? null
            }
          />
          )}


          {/* Lock banner — who holds the edit lock, request-to-edit + hand-off (atlas #601). Always
              mounted so it polls: it keeps `isLocked`/`lockedByUsername` in sync (incl. a peer locking
              the doc live) and self-hides when the doc is unlocked. */}
          <LockBanner
            owner={owner}
            repo={repo}
            docId={document.id}
            onChange={(s) => { setIsLocked(s.isLocked); setLockedByUsername(s.lockedByUsername); }}
          />

          {/* Review status banner */}
          {reviewStatus === 'pending_review' && (
            <div className="flex items-center justify-between rounded-lg border border-blue-300 bg-blue-50 px-4 py-3 text-sm text-blue-800 dark:border-blue-700 dark:bg-blue-950 dark:text-blue-200">
              <div className="flex items-center space-x-2">
                <Users className="h-4 w-4 shrink-0" />
                <span>Review requested &mdash; awaiting feedback</span>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="ml-4 shrink-0 border-blue-400 text-blue-800 hover:bg-blue-100 dark:border-blue-600 dark:text-blue-200 dark:hover:bg-blue-900"
                onClick={() => setShowReviewPanel(!showReviewPanel)}
              >
                <MessageSquare className="h-3.5 w-3.5 mr-1.5" />
                {reviews.filter((r) => r.status === 'pending').length} pending
              </Button>
            </div>
          )}
          {reviewStatus === 'approved' && (
            <div className="flex items-center justify-between rounded-lg border border-green-300 bg-green-50 px-4 py-3 text-sm text-green-800 dark:border-green-700 dark:bg-green-950 dark:text-green-200">
              <div className="flex items-center space-x-2">
                <CheckCircle2 className="h-4 w-4 shrink-0" />
                <span>
                  Approved by{' '}
                  {reviews
                    .filter((r) => r.status === 'approved')
                    .map((r) => r.reviewer_username)
                    .join(', ') || 'reviewers'}
                </span>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="ml-4 shrink-0 border-green-400 text-green-800 hover:bg-green-100 dark:border-green-600 dark:text-green-200 dark:hover:bg-green-900"
                onClick={() => setShowReviewPanel(!showReviewPanel)}
              >
                <Eye className="h-3.5 w-3.5 mr-1.5" />
                View Reviews
              </Button>
            </div>
          )}
          {(reviewStatus === 'changes_requested' || reviewStatus === 'partially_approved') && (
            <div className="flex items-center justify-between rounded-lg border border-yellow-300 bg-yellow-50 px-4 py-3 text-sm text-yellow-800 dark:border-yellow-700 dark:bg-yellow-950 dark:text-yellow-200">
              <div className="flex items-center space-x-2">
                <AlertCircle className="h-4 w-4 shrink-0" />
                <span>Changes requested &mdash; see review comments</span>
              </div>
              <Button
                variant="outline"
                size="sm"
                className="ml-4 shrink-0 border-yellow-400 text-yellow-800 hover:bg-yellow-100 dark:border-yellow-600 dark:text-yellow-200 dark:hover:bg-yellow-900"
                onClick={() => setShowReviewPanel(!showReviewPanel)}
              >
                <MessageSquare className="h-3.5 w-3.5 mr-1.5" />
                View Feedback
              </Button>
            </div>
          )}

          {/* Status bar */}
          <div className="flex items-center space-x-4 text-xs text-muted-foreground">
            <Badge variant="outline" className="text-[10px]">
              v{document.currentRevision.revisionNumber}
            </Badge>
            {isDirty && (
              <span className="text-amber-600 font-medium">Unsaved changes</span>
            )}
            {lastSaved && !isDirty && (
              <span className="text-green-600">
                Last saved: {formatDateTime(lastSaved.toISOString())}
              </span>
            )}
            {!isDirty && !lastSaved && (
              <span>
                Last updated: {formatDate(document.updatedAt)}
              </span>
            )}
          </div>

          {/* Title */}
          <div>
            {isEditing ? (
              <input
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value);
                  setIsDirty(true);
                }}
                className="w-full text-3xl font-bold bg-transparent border-none outline-none placeholder:text-muted-foreground/50"
                placeholder="Document title..."
              />
            ) : (
              <h1 className="t-display">{title}</h1>
            )}
          </div>

          <Separator />

          {/* Editor / Preview */}
          {isEditing ? (
            <div className="space-y-0">
              {/* Toolbar (formatting now lives in the rich-text editor itself) */}
              <div className="flex items-center space-x-0.5 border rounded-t-lg px-2 py-1 bg-muted/30">
                <div className="flex-1" />
                {/* Real-time co-editing toggle (atlas #602) */}
                <Button
                  variant={collaborationMode === 'live' ? 'secondary' : 'ghost'}
                  size="sm"
                  onClick={toggleCollaborationMode}
                  disabled={collabModeBusy}
                  title={collaborationMode === 'live'
                    ? 'Real-time co-editing is on — switch back to single-writer'
                    : 'Turn on real-time co-editing (everyone edits together)'}
                >
                  <Radio className="h-3.5 w-3.5 mr-1.5" />
                  {collaborationMode === 'live' ? 'Live' : 'Go Live'}
                </Button>
                {/* Import a .md file — reads the file text and loads it into the editor */}
                <input
                  ref={importInputRef}
                  type="file"
                  accept=".md,.markdown,.txt,text/markdown,text/plain"
                  className="hidden"
                  onChange={handleImportMarkdown}
                />
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs"
                  onClick={() => importInputRef.current?.click()}
                  title="Import a Markdown (.md) file into this document"
                >
                  <Upload className="h-3.5 w-3.5 mr-1.5" />
                  Import .md
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  className="h-8 text-xs"
                  onClick={() => setShowPreview(!showPreview)}
                >
                  {showPreview ? (
                    <>
                      <EyeOff className="h-3.5 w-3.5 mr-1.5" />
                      Hide Preview
                    </>
                  ) : (
                    <>
                      <Eye className="h-3.5 w-3.5 mr-1.5" />
                      Preview
                    </>
                  )}
                </Button>
              </div>

              {/* Editor + optional preview */}
              <div className={`flex ${showPreview ? 'divide-x' : ''} border border-t-0 rounded-b-lg min-h-[500px]`}>
                {/* Rich-text editor (WYSIWYG, markdown-backed). Live mode swaps in the collaborative
                    editor (Yjs/Hocuspocus) whose changes auto-snapshot to revisions (#602). */}
                <div className={showPreview ? 'w-1/2' : 'w-full'}>
                  {collaborationMode === 'live' ? (
                    <CollaborativeEditor
                      owner={owner}
                      repo={repo}
                      docId={document.id}
                      initialContent={content}
                      editable
                      minHeight="min-h-[500px]"
                      onContentChange={(md) => setContent(md)}
                    />
                  ) : (
                    <RichTextEditor
                      value={content}
                      editable
                      onChange={(md) => {
                        setContent(md);
                        setIsDirty(true);
                      }}
                      className="min-h-[500px] rounded-none rounded-bl-lg"
                    />
                  )}
                </div>
                {/* Preview pane */}
                {showPreview && (
                  <div className="w-1/2 p-4 overflow-auto max-h-[700px]">
                    <div
                      className="prose prose-sm dark:prose-invert max-w-none"
                      dangerouslySetInnerHTML={{
                        __html: renderMarkdown(content),
                      }}
                    />
                  </div>
                )}
              </div>
            </div>
          ) : (
            /* Read-only view */
            <div className="min-h-[400px]">
              {/* Toggle between span highlight-to-issue annotations and line-by-line comment threads.
                  In read-only mode the threads render view-only (no +/composer/resolve — add in the
                  Builder); when editable this is the "Review lines" composer. */}
              <div className="mb-3 flex items-center justify-end">
                <Button
                  variant={lineReview ? 'secondary' : 'outline'}
                  size="sm"
                  onClick={() => setLineReview((v) => !v)}
                  title={readOnly ? 'View line-by-line comment threads' : 'Comment on specific lines (review)'}
                >
                  <MessageSquare className="h-3.5 w-3.5 mr-1.5" />
                  {readOnly
                    ? (lineReview ? 'Show annotations' : 'Show comments')
                    : (lineReview ? 'Exit line review' : 'Review lines')}
                </Button>
              </div>
              {lineReview ? (
                <LineCommentsView
                  owner={owner}
                  repo={repo}
                  docId={document.id}
                  content={content}
                  revisionNumber={document.currentRevision.revisionNumber}
                  readOnly={readOnly}
                />
              ) : (
                <DocAnnotationLayer
                  owner={owner}
                  repo={repo}
                  docId={document.id}
                  html={renderMarkdown(content)}
                />
              )}
            </div>
          )}

          {/* Review panel */}
          {showReviewPanel && !readOnly && (
            <div className="space-y-4 mt-6">
              <Separator />
              <div className="flex items-center justify-between">
                <h3 className="text-lg font-semibold flex items-center space-x-2">
                  <MessageSquare className="h-5 w-5" />
                  <span>Reviews &amp; Comments</span>
                </h3>
                <Button variant="ghost" size="sm" onClick={() => setShowReviewPanel(false)}>
                  <ChevronUp className="h-4 w-4" />
                </Button>
              </div>

              {/* Reviews list */}
              {reviews.length === 0 && docComments.length === 0 && (
                <p className="text-sm text-muted-foreground italic py-4">
                  No reviews or comments yet.
                </p>
              )}

              {reviews.map((review) => (
                <Card key={review.id}>
                  <CardHeader className="pb-2">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center space-x-2">
                        <Avatar className="h-6 w-6">
                          <AvatarFallback className="text-[10px]">
                            {review.reviewer_username.charAt(0).toUpperCase()}
                          </AvatarFallback>
                        </Avatar>
                        <span className="text-sm font-medium">{review.reviewer_username}</span>
                        {review.status === 'approved' && (
                          <Badge className="bg-green-100 text-green-800 dark:bg-green-900 dark:text-green-200 text-[10px]">
                            Approved
                          </Badge>
                        )}
                        {review.status === 'changes_requested' && (
                          <Badge className="bg-yellow-100 text-yellow-800 dark:bg-yellow-900 dark:text-yellow-200 text-[10px]">
                            Changes Requested
                          </Badge>
                        )}
                        {review.status === 'pending' && (
                          <Badge variant="outline" className="text-[10px]">
                            Pending
                          </Badge>
                        )}
                      </div>
                      <div className="flex items-center space-x-2 text-xs text-muted-foreground">
                        {review.revision_number != null && (
                          <Badge variant="outline" className="text-[10px]">
                            v{review.revision_number}
                          </Badge>
                        )}
                        <span>{formatDate(review.created_at)}</span>
                      </div>
                    </div>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {review.body && (
                      <div
                        className="text-sm prose prose-sm dark:prose-invert max-w-none"
                        dangerouslySetInnerHTML={{ __html: renderMarkdown(review.body) }}
                      />
                    )}
                    {/* Review comments */}
                    {review.comments.length > 0 && (
                      <div className="space-y-2 border-l-2 border-muted pl-3 ml-2">
                        {review.comments.map((comment) => (
                          <div
                            key={comment.id}
                            className={`rounded-md p-3 text-sm ${
                              comment.resolved
                                ? 'bg-muted/30 opacity-60'
                                : 'bg-muted/50'
                            }`}
                          >
                            <div className="flex items-center justify-between mb-1">
                              <div className="flex items-center space-x-2">
                                <span className="font-medium text-xs">{comment.author_username}</span>
                                {comment.section_ref && (
                                  <Badge variant="outline" className="text-[10px]">
                                    {comment.section_ref}
                                  </Badge>
                                )}
                              </div>
                              <div className="flex items-center space-x-2">
                                <Checkbox
                                  checked={comment.resolved}
                                  onCheckedChange={() => handleToggleResolve(comment.id)}
                                />
                                <span className="text-[10px] text-muted-foreground">
                                  {comment.resolved ? 'Resolved' : 'Resolve'}
                                </span>
                              </div>
                            </div>
                            <p className="text-sm">{comment.body}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </CardContent>
                </Card>
              ))}

              {/* Standalone comments (not tied to a review) */}
              {docComments.filter((c) => !c.review_id).length > 0 && (
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-sm font-semibold">General Comments</CardTitle>
                  </CardHeader>
                  <CardContent className="space-y-2">
                    {(() => {
                      // Nest by parent_comment_id (a reply whose parent isn't in the set is a root).
                      const general = docComments.filter((c) => !c.review_id);
                      const ids = new Set(general.map((c) => c.id));
                      const childrenOf = (pid: string | null) => general.filter(
                        (c) => ((c.parent_comment_id && ids.has(c.parent_comment_id)) ? c.parent_comment_id : null) === pid);
                      return childrenOf(null).map((c) => (
                        <GeneralCommentThread key={c.id} comment={c} depth={0}
                          childrenOf={childrenOf} onToggleResolve={handleToggleResolve} formatDate={formatDate} />
                      ));
                    })()}
                  </CardContent>
                </Card>
              )}
            </div>
          )}

          {/* Spec Sections panel */}
          {showSectionsPanel && (
            <SpecSectionsPanel
              owner={owner}
              repo={repo}
              docId={document.id}
              sections={specSections}
              onRefresh={fetchSections}
            />
          )}
        </div>

        {/* Document info — shown on demand (keeps the editor full-width by default) */}
        {showInfo && (
        <aside className="w-80 shrink-0 space-y-4">
          <SpecAdvisorPanel owner={owner} repo={repo} docId={document.id} />
          <SpecQualityPanel owner={owner} repo={repo} docId={document.id} />
          <SpecStructurePanel owner={owner} repo={repo} docId={document.id} />
          {/* Document metadata */}
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-sm font-semibold">Document Info</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Author</span>
                <div className="flex items-center space-x-1.5">
                  <Avatar className="h-5 w-5">
                    <AvatarFallback className="text-[10px]">
                      {document.author.username.charAt(0).toUpperCase()}
                    </AvatarFallback>
                  </Avatar>
                  <span className="font-medium">{document.author.username}</span>
                </div>
              </div>
              <Separator />
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Created</span>
                <span>{formatDate(document.createdAt)}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Updated</span>
                <span>{formatDate(document.updatedAt)}</span>
              </div>
              <Separator />
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Revisions</span>
                <Badge variant="secondary" className="text-xs">
                  {document.revisions.length}
                </Badge>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground">Words</span>
                <span>{wordCount}</span>
              </div>
              {document.folderName && (
                <>
                  <Separator />
                  <div className="flex items-center justify-between">
                    <span className="text-muted-foreground">Folder</span>
                    <span className="flex items-center space-x-1">
                      <Folder className="h-3.5 w-3.5 text-primary" />
                      <span>{document.folderName}</span>
                    </span>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          {/* Revision History (inline in sidebar) */}
          <Card>
            <CardHeader className="pb-3">
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm font-semibold">Revision History</CardTitle>
                {/* Version history + revert is command-driven now (atlas #447 follow-up) — no CTA
                    on the read-only page; the inline recent list below stays for reference. */}
                {!readOnly && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="h-6 px-2 text-xs"
                    onClick={() => setShowHistory(true)}
                  >
                    View All
                  </Button>
                )}
              </div>
            </CardHeader>
            <CardContent className="space-y-2">
              {document.revisions.slice(0, 3).map((revision) => (
                <div
                  key={revision.id}
                  className="flex items-start space-x-2 p-2 rounded-md hover:bg-muted/50 transition-colors"
                >
                  <div className="h-6 w-6 rounded-full bg-muted flex items-center justify-center shrink-0 mt-0.5">
                    <span className="text-[10px] font-mono font-bold">
                      {revision.revisionNumber}
                    </span>
                  </div>
                  <div className="flex-1 min-w-0">
                    <p className="text-xs font-medium truncate">
                      {revision.summary || 'No summary'}
                    </p>
                    <div className="flex items-center space-x-1 text-[10px] text-muted-foreground mt-0.5">
                      <span>{revision.editor.username}</span>
                      <span>-</span>
                      <span>{formatDate(revision.createdAt)}</span>
                    </div>
                  </div>
                </div>
              ))}
            </CardContent>
          </Card>

          {/* Formatting help (when editing) */}
          {isEditing && (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-sm font-semibold">Markdown Reference</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="text-xs text-muted-foreground space-y-1.5 font-mono">
                  <div className="flex justify-between">
                    <span>**bold**</span>
                    <span className="font-sans font-bold">bold</span>
                  </div>
                  <div className="flex justify-between">
                    <span>*italic*</span>
                    <span className="font-sans italic">italic</span>
                  </div>
                  <div className="flex justify-between">
                    <span># Heading</span>
                    <span className="font-sans font-semibold">Heading</span>
                  </div>
                  <div className="flex justify-between">
                    <span>`code`</span>
                    <code className="font-sans bg-muted px-1 rounded text-[10px]">code</code>
                  </div>
                  <div className="flex justify-between">
                    <span>[link](url)</span>
                    <span className="font-sans text-primary underline">link</span>
                  </div>
                  <div className="flex justify-between">
                    <span>- item</span>
                    <span className="font-sans">bullet list</span>
                  </div>
                  <div className="flex justify-between">
                    <span>1. item</span>
                    <span className="font-sans">numbered list</span>
                  </div>
                  <div className="flex justify-between">
                    <span>```code```</span>
                    <span className="font-sans">code block</span>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}
        </aside>
        )}
      </div>

      {/* Import mode dialog — only when the doc already has content */}
      <Dialog
        open={importPending !== null}
        onOpenChange={(open) => {
          if (!open) setImportPending(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Import "{importPending?.name}"</DialogTitle>
            <DialogDescription>
              This document already has content. Append the imported file to the end,
              or replace the current content with it? Saving creates a new revision
              either way, so the current version stays in the history.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" onClick={() => setImportPending(null)}>
              Cancel
            </Button>
            <Button variant="outline" onClick={() => applyImport('append')}>
              <Plus className="h-4 w-4 mr-1.5" />
              Append
            </Button>
            <Button variant="destructive" onClick={() => applyImport('replace')}>
              <Upload className="h-4 w-4 mr-1.5" />
              Replace
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Save Dialog */}
      <Dialog open={showSaveDialog} onOpenChange={setShowSaveDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Save Document Revision</DialogTitle>
            <DialogDescription>
              Describe the changes you made in this revision.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <label className="text-sm font-medium">Revision summary</label>
              <Input
                placeholder="e.g., Updated installation instructions"
                value={saveMessage}
                onChange={(e) => setSaveMessage(e.target.value)}
                autoFocus
              />
            </div>
            <div className="text-xs text-muted-foreground">
              This will create revision v{document.currentRevision.revisionNumber + 1}
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setShowSaveDialog(false)}>
              Cancel
            </Button>
            <Button onClick={handleConfirmSave} disabled={isSaving}>
              <Save className="h-4 w-4 mr-1.5" />
              {isSaving ? 'Saving...' : 'Save Revision'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Full History Dialog */}
      <Dialog open={showHistory} onOpenChange={setShowHistory}>
        <DialogContent className="max-w-2xl">
          <DialogHeader>
            <DialogTitle>Revision History</DialogTitle>
            <DialogDescription>
              View and restore previous versions of this document.
            </DialogDescription>
          </DialogHeader>
          <div className="max-h-[500px] overflow-y-auto space-y-2 py-2">
            {document.revisions.map((revision) => {
              const isCurrent =
                revision.revisionNumber === document.currentRevision.revisionNumber;
              return (
                <div
                  key={revision.id}
                  className={`flex items-center justify-between p-4 rounded-lg border transition-colors ${
                    isCurrent ? 'border-primary/30 bg-primary/5' : 'hover:bg-muted/50'
                  }`}
                >
                  <div className="flex items-start space-x-3 flex-1 min-w-0">
                    <div className="h-8 w-8 rounded-full bg-muted flex items-center justify-center shrink-0">
                      <span className="text-xs font-mono font-bold">
                        {revision.revisionNumber}
                      </span>
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center space-x-2">
                        <span className="text-sm font-medium">{revision.title}</span>
                        {isCurrent && (
                          <Badge variant="default" className="text-[10px] px-1.5">
                            Current
                          </Badge>
                        )}
                      </div>
                      {revision.summary && (
                        <p className="text-xs text-muted-foreground mt-0.5">
                          {revision.summary}
                        </p>
                      )}
                      <div className="flex items-center space-x-3 mt-1.5 text-xs text-muted-foreground">
                        <div className="flex items-center space-x-1">
                          <Avatar className="h-4 w-4">
                            <AvatarFallback className="text-[8px]">
                              {revision.editor.username.charAt(0).toUpperCase()}
                            </AvatarFallback>
                          </Avatar>
                          <span>{revision.editor.username}</span>
                        </div>
                        <div className="flex items-center space-x-1">
                          <Clock className="h-3 w-3" />
                          <span>{formatDateTime(revision.createdAt)}</span>
                        </div>
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center space-x-2 ml-4 shrink-0">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setViewingRevision(revision)}
                    >
                      <Eye className="h-3.5 w-3.5 mr-1" />
                      View
                    </Button>
                    {!isCurrent && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => handleRevert(revision)}
                      >
                        <RotateCcw className="h-3.5 w-3.5 mr-1" />
                        Revert
                      </Button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </DialogContent>
      </Dialog>

      {/* View Revision Dialog */}
      <Dialog
        open={viewingRevision !== null}
        onOpenChange={(open) => {
          if (!open) setViewingRevision(null);
        }}
      >
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>
              Revision v{viewingRevision?.revisionNumber} - {viewingRevision?.title}
            </DialogTitle>
            <DialogDescription>
              {viewingRevision?.summary || 'No summary provided'} -{' '}
              {viewingRevision?.editor.username},{' '}
              {viewingRevision ? formatDateTime(viewingRevision.createdAt) : ''}
            </DialogDescription>
          </DialogHeader>
          {/* Rendered / Diff-vs-current toggle */}
          {viewingRevision &&
            viewingRevision.revisionNumber !== document.currentRevision.revisionNumber && (
              <div className="flex items-center gap-1 text-xs">
                <Button variant={diffMode ? 'ghost' : 'secondary'} size="sm" className="h-7 text-xs"
                        onClick={() => setDiffMode(false)}>Rendered</Button>
                <Button variant={diffMode ? 'secondary' : 'ghost'} size="sm" className="h-7 text-xs"
                        onClick={() => setDiffMode(true)}>Diff vs current</Button>
              </div>
            )}
          <div className="max-h-[500px] overflow-y-auto border rounded-md p-4">
            {viewRevLoading ? (
              <p className="text-sm text-muted-foreground italic">Loading revision…</p>
            ) : diffMode ? (
              <pre className="text-xs font-mono whitespace-pre-wrap leading-5">
                {lineDiff(viewRevContent ?? '', content).map((d, idx) => (
                  <div
                    key={idx}
                    className={
                      d.type === 'add' ? 'bg-green-500/15 text-green-700 dark:text-green-400'
                      : d.type === 'del' ? 'bg-red-500/15 text-red-700 dark:text-red-400'
                      : 'text-muted-foreground'
                    }
                  >
                    <span className="select-none opacity-60 mr-2">{d.type === 'add' ? '+' : d.type === 'del' ? '-' : ' '}</span>
                    {d.text || ' '}
                  </div>
                ))}
              </pre>
            ) : viewRevContent ? (
              <div
                className="prose prose-sm dark:prose-invert max-w-none"
                dangerouslySetInnerHTML={{ __html: renderMarkdown(viewRevContent) }}
              />
            ) : (
              <p className="text-sm text-muted-foreground italic">
                This revision has no content.
              </p>
            )}
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setViewingRevision(null)}>
              Close
            </Button>
            {viewingRevision &&
              viewingRevision.revisionNumber !==
                document.currentRevision.revisionNumber && (
                <Button onClick={() => handleRevert(viewingRevision)}>
                  <RotateCcw className="h-4 w-4 mr-1.5" />
                  Revert to This Version
                </Button>
              )}
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Lock Document Dialog */}
      <Dialog open={showLockDialog} onOpenChange={setShowLockDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Lock Document</DialogTitle>
            <DialogDescription>
              Locking this document will prevent anyone from editing it until it is unlocked.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <label className="text-sm font-medium">Reason (optional)</label>
              <Input
                placeholder="e.g., Spec finalized for sprint 12"
                value={lockReasonInput}
                onChange={(e) => setLockReasonInput(e.target.value)}
                autoFocus
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowLockDialog(false); setLockReasonInput(''); }}>
              Cancel
            </Button>
            <Button onClick={handleLock} disabled={isLocking}>
              <Lock className="h-4 w-4 mr-1.5" />
              {isLocking ? 'Locking...' : 'Lock Document'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Unlock Document Dialog */}
      <Dialog open={showUnlockDialog} onOpenChange={setShowUnlockDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Unlock Document</DialogTitle>
            <DialogDescription>
              Unlocking this document will allow edits again.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <label className="text-sm font-medium">Reason (optional)</label>
              <Input
                placeholder="e.g., Spec needs revision after review"
                value={unlockReasonInput}
                onChange={(e) => setUnlockReasonInput(e.target.value)}
                autoFocus
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => { setShowUnlockDialog(false); setUnlockReasonInput(''); }}>
              Cancel
            </Button>
            <Button onClick={handleUnlock} disabled={isLocking}>
              <Unlock className="h-4 w-4 mr-1.5" />
              {isLocking ? 'Unlocking...' : 'Unlock Document'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Request Review Dialog */}
      <Dialog open={showRequestReviewDialog} onOpenChange={setShowRequestReviewDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Request Review</DialogTitle>
            <DialogDescription>
              Request feedback on this document from team members.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label htmlFor="reviewer-usernames" className="text-sm font-medium">
                Reviewer usernames (comma-separated)
              </Label>
              <Input
                id="reviewer-usernames"
                placeholder="e.g., alice, bob, charlie"
                value={reviewerUsernamesInput}
                onChange={(e) => setReviewerUsernamesInput(e.target.value)}
                autoFocus
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="review-message" className="text-sm font-medium">
                Message (optional)
              </Label>
              <Textarea
                id="review-message"
                placeholder="Please review the updated API section..."
                value={requestReviewMessage}
                onChange={(e) => setRequestReviewMessage(e.target.value)}
                rows={3}
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setShowRequestReviewDialog(false);
                setReviewerUsernamesInput('');
                setRequestReviewMessage('');
              }}
            >
              Cancel
            </Button>
            <Button
              onClick={handleRequestReview}
              disabled={isRequestingReview || !reviewerUsernamesInput.trim()}
            >
              <Send className="h-4 w-4 mr-1.5" />
              {isRequestingReview ? 'Requesting...' : 'Request Review'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Submit Review Dialog */}
      <Dialog open={showSubmitReviewDialog} onOpenChange={setShowSubmitReviewDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Submit Review</DialogTitle>
            <DialogDescription>
              Review this document and approve or request changes.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-3">
              <Label className="text-sm font-medium">Decision</Label>
              <RadioGroup
                value={reviewDecision}
                onValueChange={(value) =>
                  setReviewDecision(value as 'approved' | 'changes_requested')
                }
              >
                <div className="flex items-center space-x-2">
                  <RadioGroupItem value="approved" id="review-approve" />
                  <Label htmlFor="review-approve" className="flex items-center space-x-2 cursor-pointer">
                    <CheckCircle2 className="h-4 w-4 text-green-600" />
                    <span>Approve</span>
                  </Label>
                </div>
                <div className="flex items-center space-x-2">
                  <RadioGroupItem value="changes_requested" id="review-changes" />
                  <Label htmlFor="review-changes" className="flex items-center space-x-2 cursor-pointer">
                    <AlertCircle className="h-4 w-4 text-yellow-600" />
                    <span>Request Changes</span>
                  </Label>
                </div>
              </RadioGroup>
            </div>
            <div className="space-y-2">
              <Label htmlFor="review-body" className="text-sm font-medium">
                Review comments (optional)
              </Label>
              <Textarea
                id="review-body"
                placeholder="Overall feedback on this document..."
                value={reviewBody}
                onChange={(e) => setReviewBody(e.target.value)}
                rows={4}
              />
            </div>
            <div className="text-xs text-muted-foreground">
              Reviewing revision v{document.currentRevision.revisionNumber}
            </div>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setShowSubmitReviewDialog(false);
                setReviewBody('');
                setReviewDecision('approved');
              }}
            >
              Cancel
            </Button>
            <Button onClick={handleSubmitReview} disabled={isSubmittingReview}>
              {reviewDecision === 'approved' ? (
                <CheckCircle2 className="h-4 w-4 mr-1.5" />
              ) : (
                <AlertCircle className="h-4 w-4 mr-1.5" />
              )}
              {isSubmittingReview
                ? 'Submitting...'
                : reviewDecision === 'approved'
                  ? 'Approve'
                  : 'Request Changes'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Add Comment Dialog */}
      <Dialog open={showAddCommentDialog} onOpenChange={setShowAddCommentDialog}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add Comment</DialogTitle>
            <DialogDescription>
              Add a comment on this document. Optionally reference a specific section.
            </DialogDescription>
          </DialogHeader>
          <div className="space-y-4 py-2">
            <div className="space-y-2">
              <Label htmlFor="comment-body" className="text-sm font-medium">
                Comment
              </Label>
              <MentionTextarea
                owner={owner}
                repo={repo}
                id="comment-body"
                placeholder="Your comment..."
                value={commentBody}
                onChange={(e) => setCommentBody(e.target.value)}
                rows={4}
                autoFocus
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="comment-section" className="text-sm font-medium">
                Section reference (optional)
              </Label>
              <Input
                id="comment-section"
                placeholder='e.g., "Section 2: OAuth" or "Line 42"'
                value={commentSectionRef}
                onChange={(e) => setCommentSectionRef(e.target.value)}
              />
            </div>
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              onClick={() => {
                setShowAddCommentDialog(false);
                setCommentBody('');
                setCommentSectionRef('');
              }}
            >
              Cancel
            </Button>
            <Button
              onClick={handleAddComment}
              disabled={isAddingComment || !commentBody.trim()}
            >
              <MessageSquare className="h-4 w-4 mr-1.5" />
              {isAddingComment ? 'Adding...' : 'Add Comment'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
