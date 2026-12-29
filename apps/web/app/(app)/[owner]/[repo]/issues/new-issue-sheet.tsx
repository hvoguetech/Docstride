'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import * as Dialog from '@radix-ui/react-dialog';
import { toast } from 'sonner';
import {
  ArrowDown,
  ArrowUp,
  Bug,
  Check,
  ChevronDown,
  ChevronRight,
  CircleDot,
  FileText,
  Flame,
  Folder,
  Layers,
  Minus,
  Plus,
  Rocket,
  Sparkles,
  Target,
  Ticket,
  Wrench,
  X,
} from 'lucide-react';
import { apiFetch, useApi } from '@/lib/use-api';
import { useCurrentUser } from '@/lib/use-current-user';
import { cn } from '@/lib/utils';
import { formatDate } from '@/lib/format-date';
import { Button } from '@/components/ui/button';
import { RichTextEditor } from '@/components/rich-text-editor';
import { AttachmentUploader, type UploadedAttachment } from '@/components/attachments/attachment-uploader';
import { SimilarIssuesHint } from '@/components/issues/similar-issues-hint';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from '@/components/ui/tooltip';
import { issueHref } from '@/lib/issue-key';
import { ESTIMATES, pointsLabel } from '@/lib/issue-fields';
import { TemplatesDialog, type IssueTemplate } from './templates-dialog';

type Priority = 'low' | 'normal' | 'high' | 'critical';
type IssueType = 'task' | 'bug' | 'feature' | 'epic' | 'chore' | 'ticket';

const TYPES: { id: IssueType; label: string; Icon: typeof CircleDot; tone: string }[] = [
  { id: 'task', label: 'Task', Icon: CircleDot, tone: 'text-primary dark:text-accent-foreground' },
  { id: 'bug', label: 'Bug', Icon: Bug, tone: 'text-red-600 dark:text-red-400' },
  { id: 'feature', label: 'Feature', Icon: Sparkles, tone: 'text-blue-600 dark:text-blue-400' },
  { id: 'epic', label: 'Epic', Icon: Layers, tone: 'text-purple-600 dark:text-purple-400' },
  { id: 'chore', label: 'Chore', Icon: Wrench, tone: 'text-muted-foreground' },
  { id: 'ticket', label: 'Ticket', Icon: Ticket, tone: 'text-amber-600 dark:text-amber-400' },
];
const PRIORITIES: { id: Priority; label: string; icon: React.ReactNode }[] = [
  { id: 'critical', label: 'Critical', icon: <Flame aria-hidden className="h-4 w-4 text-red-600 dark:text-red-400" /> },
  { id: 'high', label: 'High', icon: <ArrowUp aria-hidden className="h-4 w-4 text-orange-600 dark:text-orange-400" /> },
  { id: 'normal', label: 'Normal', icon: <Minus aria-hidden className="h-4 w-4 text-blue-600 dark:text-blue-400" /> },
  { id: 'low', label: 'Low', icon: <ArrowDown aria-hidden className="h-4 w-4 text-muted-foreground" /> },
];

// Same row and value styles as the Properties panel on the issue page.
const propValue =
  'flex min-h-[30px] w-full min-w-0 flex-wrap items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-[13px] outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring data-[state=open]:bg-muted';
const PropRow = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <div className="grid grid-cols-[88px_minmax(0,1fr)] items-center gap-2">
    <span aria-hidden className="text-[12.5px] text-muted-foreground">{label}</span>
    <div className="-ml-1.5 min-w-0">{children}</div>
  </div>
);
const SrName = ({ children }: { children: string }) => <span className="sr-only">{children}: </span>;
const AddHint = ({ children }: { children: string }) => (
  <span className="inline-flex items-center gap-1 text-muted-foreground">
    <Plus aria-hidden className="h-3.5 w-3.5" />
    {children}
  </span>
);
const Tick = ({ on }: { on: boolean }) => (
  <Check aria-hidden className={cn('ml-auto h-4 w-4 text-primary', !on && 'invisible')} />
);

/**
 * New issue as a side sheet over the Issues list (sample C2): the list stays where it was,
 * the same Properties rows as the issue page, ⌘/Ctrl+Enter to create, and "Create another"
 * to keep going. ✕, Esc or a click outside closes it and keeps the draft; Cancel discards it.
 * While one of its menus is open, a click outside (or Esc) only closes that menu.
 */
export function NewIssueSheet({
  owner,
  repo,
  open,
  onOpenChange,
  onCreated,
}: {
  owner: string;
  repo: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated?: (issueNumber: number) => void;
}) {
  const router = useRouter();
  const { user } = useCurrentUser();
  const titleRef = useRef<HTMLInputElement>(null);

  // Load the pickers' data only once the sheet has been opened.
  const [started, setStarted] = useState(false);
  useEffect(() => { if (open) setStarted(true); }, [open]);
  const base = started ? `/repos/${owner}/${repo}` : null;
  const { data: realLabels } = useApi<any[]>(base && `${base}/issues/labels`);
  const { data: realMilestones } = useApi<any[]>(base && `${base}/issues/milestones`);
  const { data: realReleases } = useApi<{ releases: any[] }>(base && `${base}/releases`);
  const { data: realGroups } = useApi<{ groups: any[] }>(base && `${base}/groups`);
  const { data: realFolders } = useApi<any[]>(base && `${base}/folders`);
  // No user-list endpoint exposes ids, so assignee candidates come from this repo's issues
  // plus the signed-in user (same approach as the full New issue page).
  const { data: issuesData } = useApi<{ issues: any[] }>(base && `${base}/issues?state=all&limit=100`);

  const { data: templatesResp, refetch: reloadTemplates } = useApi<{ templates: IssueTemplate[] }>(base && `${base}/issue-templates`);
  const templates = templatesResp?.templates ?? [];
  const [templatesOpen, setTemplatesOpen] = useState(false);
  const [templateName, setTemplateName] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [estimate, setEstimate] = useState<number | null>(null);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [type, setType] = useState<IssueType>('task');
  const [priority, setPriority] = useState<Priority>('normal');
  const [labels, setLabels] = useState<string[]>([]);
  const [assignees, setAssignees] = useState<string[]>([]);
  const [milestone, setMilestone] = useState('');
  const [release, setRelease] = useState('');
  const [groups, setGroups] = useState<string[]>([]);
  const [folders, setFolders] = useState<string[]>([]);
  const [attachments, setAttachments] = useState<UploadedAttachment[]>([]);
  const [createAnother, setCreateAnother] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  const availableLabels = (realLabels ?? []).map((l: any) => ({ id: l.id as string, name: l.name as string, color: l.color as string }));
  const availableMilestones = (realMilestones ?? []).map((m: any) => ({ id: m.id as string, title: m.title as string, due: m.due_date as string | null }));
  const availableReleases = (realReleases?.releases ?? []).map((r: any) => ({ id: r.id as string, name: r.name as string }));
  const availableFolders = (realFolders ?? []).map((f: any) => ({ id: f.id as string, name: (f.path || f.name) as string }));
  const availableGroups = useMemo(() => {
    const out: { id: string; path: string; name: string; depth: number }[] = [];
    const walk = (n: any, depth: number) => {
      if (n?.id) out.push({ id: n.id, path: n.path, name: n.name, depth });
      (n?.children || []).forEach((c: any) => walk(c, depth + 1));
    };
    (realGroups?.groups ?? []).forEach((g: any) => walk(g, 0));
    return out;
  }, [realGroups]);
  const availableAssignees = useMemo(() => {
    const byId: Record<string, { id: string; username: string }> = {};
    if (user?.id) byId[user.id] = { id: user.id, username: user.username };
    (issuesData?.issues ?? []).forEach((iss: any) =>
      (iss.assignees ?? []).forEach((a: any) => { if (a?.id) byId[a.id] = { id: a.id, username: a.username }; }),
    );
    return Object.values(byId);
  }, [issuesData, user]);

  const toggle = (list: string[], set: (v: string[]) => void, id: string) =>
    set(list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

  const clearText = () => { setTitle(''); setBody(''); setAttachments([]); setError(''); };
  // A template fills the fields it sets; assignee, milestone and the rest stay as you had them.
  const applyTemplate = (t: IssueTemplate) => {
    setTemplateName(t.name);
    setTitle(t.title);
    setBody(t.body);
    setType(t.type as IssueType);
    setPriority(t.priority as Priority);
    setEstimate(t.estimate);
    setLabels(availableLabels.filter((l) => t.label_ids.includes(l.id)).map((l) => l.name));
    setError('');
  };
  const clearAll = () => {
    clearText();
    setType('task'); setPriority('normal'); setLabels([]); setAssignees([]);
    setMilestone(''); setRelease(''); setGroups([]); setFolders([]);
    setDueDate(''); setEstimate(null); setTemplateName('');
  };

  const submit = async () => {
    if (saving) return;
    if (!title.trim()) {
      setError('Add a title to create the issue.');
      titleRef.current?.focus();
      return;
    }
    setSaving(true);
    setError('');
    try {
      const result = await apiFetch<any>(`/repos/${owner}/${repo}/issues`, {
        method: 'POST',
        body: JSON.stringify({
          title: title.trim(),
          body: body.trim() || null,
          type,
          priority,
          label_ids: availableLabels.filter((l) => labels.includes(l.name)).map((l) => l.id),
          assignee_ids: assignees,
          due_date: dueDate || null,
          estimate,
          milestone_id: milestone || null,
          release_id: release || null,
          group_ids: groups,
          folder_ids: folders,
          attachment_ids: attachments.map((a) => a.id),
        }),
      });
      const n = result?.number as number | undefined;
      toast.success(n ? `Issue #${n} created` : 'Issue created', {
        description: title.trim(),
        // Bottom centre: clear of the sheet's Cancel / Create buttons (the app default is bottom-right).
        position: 'bottom-center',
        // The open sheet makes the rest of the page inert; keep the toast (and its View button) clickable.
        className: 'pointer-events-auto',
        action: n ? { label: 'View', onClick: () => router.push(issueHref(owner, repo, n)) } : undefined,
      });
      if (n) onCreated?.(n);
      if (createAnother) {
        // Keep type, priority, labels and the rest for the next one; start a fresh title.
        clearText();
        titleRef.current?.focus();
      } else {
        clearAll();
        onOpenChange(false);
      }
    } catch (err: any) {
      setError(err?.message || 'Could not create the issue. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  const mod = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl';
  const typeMeta = TYPES.find((t) => t.id === type) ?? TYPES[0];
  const prioMeta = PRIORITIES.find((p) => p.id === priority) ?? PRIORITIES[2];
  const selectedLabels = availableLabels.filter((l) => labels.includes(l.name));
  const selectedAssignees = availableAssignees.filter((a) => assignees.includes(a.id));
  const ms = availableMilestones.find((m) => m.id === milestone);
  const rel = availableReleases.find((r) => r.id === release);
  const selectedGroups = availableGroups.filter((g) => groups.includes(g.id));
  const keepOpen = (e: Event) => e.preventDefault(); // multi-select menus stay open
  // Is a property menu open (or did one just close)? Then a click outside / Esc belongs to that menu
  // and must not also close the sheet. The time check covers the menu closing first in the same click.
  const menusOpen = useRef(0);
  const menuClosedAt = useRef(0);
  const trackMenu = (isOpen: boolean) => {
    if (isOpen) menusOpen.current += 1;
    else {
      menusOpen.current = Math.max(0, menusOpen.current - 1);
      menuClosedAt.current = Date.now();
    }
  };
  const menuBusy = () => menusOpen.current > 0 || Date.now() - menuClosedAt.current < 400;
  useEffect(() => { if (open) menusOpen.current = 0; }, [open]);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/10 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 dark:bg-black/40" />
        <Dialog.Content
          aria-describedby={undefined}
          onOpenAutoFocus={(e) => { e.preventDefault(); titleRef.current?.focus(); }}
          onInteractOutside={(e) => {
            // A click outside an open menu only closes the menu; a click on a toast (e.g. "View") is not "outside".
            if (menuBusy() || (e.target as Element | null)?.closest?.('[data-sonner-toaster]')) e.preventDefault();
          }}
          onEscapeKeyDown={(e) => { if (menuBusy()) e.preventDefault(); }}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); submit(); }
          }}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[580px] flex-col border-l border-border bg-card text-foreground shadow-[-24px_0_48px_-24px_rgba(16,18,29,0.35)] outline-none data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right data-[state=closed]:duration-150 data-[state=open]:duration-200"
        >
          <>
            <header className="flex h-[52px] shrink-0 items-center gap-2 border-b border-border pl-4 pr-2">
              <span className="inline-flex h-7 min-w-0 items-center gap-1.5 rounded-md bg-muted px-2 text-[12.5px] font-medium">
                <Folder aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <span className="truncate">{repo}</span>
              </span>
              <ChevronRight aria-hidden className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
              <Dialog.Title className="text-[13px] font-semibold">New issue</Dialog.Title>
              <TooltipProvider delayDuration={300}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <Dialog.Close
                      aria-label="Close (the draft is kept)"
                      className="ml-auto grid h-8 w-8 place-items-center rounded-md text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <X aria-hidden className="h-4 w-4" />
                    </Dialog.Close>
                  </TooltipTrigger>
                  <TooltipContent side="bottom">Close — the draft is kept</TooltipContent>
                </Tooltip>
              </TooltipProvider>
            </header>

            {/* relative: keeps absolutely positioned screen-reader text inside this scroll area */}
            <div className="relative min-h-0 flex-1 overflow-y-auto px-5 pb-6 pt-4">
              <div className="mb-2 flex justify-end">
                <DropdownMenu onOpenChange={trackMenu}>
                  <DropdownMenuTrigger className="inline-flex h-7 max-w-[240px] items-center gap-1.5 rounded-md border border-border px-2 text-[12.5px] text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
                    <FileText aria-hidden className="h-3.5 w-3.5 shrink-0" />
                    <span className="truncate">{templateName || 'Template'}</span>
                    <ChevronDown aria-hidden className="h-3.5 w-3.5" />
                  </DropdownMenuTrigger>
                  <DropdownMenuContent align="end" className="max-h-[320px] w-60 overflow-y-auto">
                    {templates.length === 0 && <DropdownMenuItem disabled>No templates yet</DropdownMenuItem>}
                    {templates.map((t) => (
                      <DropdownMenuItem key={t.id} className="cursor-pointer gap-2" onSelect={() => applyTemplate(t)}>
                        <span className="truncate">{t.name}</span>
                        <Tick on={templateName === t.name} />
                      </DropdownMenuItem>
                    ))}
                    <DropdownMenuItem className="cursor-pointer border-t border-border text-muted-foreground" onSelect={() => setTemplatesOpen(true)}>
                      Manage templates…
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              </div>
              <TemplatesDialog
                owner={owner} repo={repo} open={templatesOpen} onOpenChange={setTemplatesOpen}
                templates={templates} onChanged={() => void reloadTemplates()}
                draft={{ id: null, name: '', title, body, type, priority, estimate,
                  label_ids: availableLabels.filter((l) => labels.includes(l.name)).map((l) => l.id) }}
              />

              <label htmlFor="new-issue-title" className="sr-only">Title (required)</label>
              <input
                id="new-issue-title"
                ref={titleRef}
                value={title}
                onChange={(e) => { setTitle(e.target.value); if (error) setError(''); }}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) e.preventDefault(); }}
                placeholder="Issue title"
                autoComplete="off"
                aria-required="true"
                aria-invalid={!!error && !title.trim()}
                className="w-full bg-transparent text-[20px] font-bold leading-7 tracking-tight outline-none placeholder:font-semibold placeholder:text-muted-foreground"
              />
              <div className="mt-1">
                <SimilarIssuesHint owner={owner} repo={repo} title={title} body={body} />
              </div>

              <div className="mt-3 overflow-hidden rounded-xl border border-border">
                <RichTextEditor value={body} onChange={setBody} mentions={{ owner, repo }} blocks={{}} minHeight="min-h-[150px]" />
                <div className="border-t border-border px-3 py-2">
                  <AttachmentUploader owner={owner} repo={repo} value={attachments} onChange={setAttachments} />
                </div>
              </div>

              <section aria-labelledby="new-issue-properties" className="mt-5">
                <h3 id="new-issue-properties" className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.06em] text-muted-foreground">
                  Properties
                </h3>
                <div className="space-y-0.5">
                  <PropRow label="Type">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Type</SrName>
                        <typeMeta.Icon aria-hidden className={cn('h-4 w-4', typeMeta.tone)} />
                        {typeMeta.label}
                        <ChevronDown aria-hidden className="h-3.5 w-3.5 text-muted-foreground" />
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-48">
                        {TYPES.map((t) => (
                          <DropdownMenuItem key={t.id} className="cursor-pointer gap-2" onSelect={() => setType(t.id)}>
                            <t.Icon aria-hidden className={cn('h-4 w-4', t.tone)} />
                            {t.label}
                            <Tick on={type === t.id} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Assignee">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Assignee</SrName>
                        {selectedAssignees.length ? selectedAssignees.map((a) => (
                          <span key={a.id} className="inline-flex items-center gap-1.5">
                            <span
                              aria-hidden
                              className={cn(
                                'grid h-5 w-5 place-items-center rounded-full text-[8.5px] font-semibold',
                                a.id === user?.id
                                  ? 'bg-primary text-primary-foreground dark:bg-accent dark:text-accent-foreground dark:ring-1 dark:ring-inset dark:ring-primary'
                                  : 'bg-accent text-accent-foreground',
                              )}
                            >
                              {a.username.slice(0, 2).toUpperCase()}
                            </span>
                            {a.username}
                          </span>
                        )) : <AddHint>Assign</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-56">
                        {availableAssignees.length === 0 && (
                          <DropdownMenuItem disabled>No people to assign yet</DropdownMenuItem>
                        )}
                        {availableAssignees.map((a) => (
                          <DropdownMenuItem key={a.id} className="cursor-pointer gap-2" onSelect={() => setAssignees(assignees.includes(a.id) ? [] : [a.id])}>
                            <span aria-hidden className="grid h-5 w-5 place-items-center rounded-full bg-accent text-[8.5px] font-semibold text-accent-foreground">
                              {a.username.slice(0, 2).toUpperCase()}
                            </span>
                            {a.username}
                            {a.id === user?.id && <span className="text-[11.5px] text-muted-foreground">you</span>}
                            <Tick on={assignees.includes(a.id)} />
                          </DropdownMenuItem>
                        ))}
                        <div className="mt-1 border-t border-border px-2 pb-1 pt-2 text-[11.5px] leading-snug text-muted-foreground">
                          One person per issue. Add anyone else as a subscriber.
                        </div>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Labels">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Labels</SrName>
                        {selectedLabels.length ? selectedLabels.map((l) => (
                          <span
                            key={l.id}
                            style={{ '--lc': l.color } as React.CSSProperties}
                            className="issue-label inline-flex h-5 items-center rounded-full border px-2 text-[11px] font-semibold"
                          >
                            {l.name}
                          </span>
                        )) : <AddHint>Add labels</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="max-h-[320px] w-56 overflow-y-auto">
                        {availableLabels.length === 0 && <DropdownMenuItem disabled>No labels in this project</DropdownMenuItem>}
                        {availableLabels.map((l) => (
                          <DropdownMenuItem key={l.id} className="cursor-pointer gap-2" onSelect={(e) => { keepOpen(e); toggle(labels, setLabels, l.name); }}>
                            <span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: l.color }} />
                            {l.name}
                            <Tick on={labels.includes(l.name)} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Priority">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Priority</SrName>
                        {prioMeta.icon}
                        {prioMeta.label}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-44">
                        {PRIORITIES.map((p) => (
                          <DropdownMenuItem key={p.id} className="cursor-pointer gap-2" onSelect={() => setPriority(p.id)}>
                            {p.icon}
                            {p.label}
                            <Tick on={priority === p.id} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Due date">
                    <span className={propValue}>
                      <input type="date" aria-label="Due date" value={dueDate} onChange={(e) => setDueDate(e.target.value)}
                        className="bg-transparent text-[13px] outline-none dark:[color-scheme:dark]" />
                    </span>
                  </PropRow>

                  <PropRow label="Estimate">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Estimate</SrName>
                        {estimate != null ? pointsLabel(estimate) : <AddHint>Set estimate</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-44">
                        <DropdownMenuItem className="cursor-pointer gap-2 text-muted-foreground" onSelect={() => setEstimate(null)}>
                          No estimate
                          <Tick on={estimate == null} />
                        </DropdownMenuItem>
                        {ESTIMATES.map((n) => (
                          <DropdownMenuItem key={n} className="cursor-pointer gap-2" onSelect={() => setEstimate(n)}>
                            {pointsLabel(n)}
                            <Tick on={estimate === n} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Milestone">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Milestone</SrName>
                        {ms ? (
                          <>
                            <Target aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <span className="truncate">{ms.title}</span>
                            {ms.due && <span className="text-[12px] text-muted-foreground">· due {formatDate(ms.due)}</span>}
                          </>
                        ) : <AddHint>Set milestone</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-60">
                        <DropdownMenuItem className="cursor-pointer gap-2 text-muted-foreground" onSelect={() => setMilestone('')}>
                          No milestone
                          <Tick on={!milestone} />
                        </DropdownMenuItem>
                        {availableMilestones.map((m) => (
                          <DropdownMenuItem key={m.id} className="cursor-pointer gap-2" onSelect={() => setMilestone(m.id)}>
                            <Target aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <span className="truncate">{m.title}</span>
                            <Tick on={milestone === m.id} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Release">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Release</SrName>
                        {rel ? (
                          <>
                            <Rocket aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <span className="truncate">{rel.name}</span>
                          </>
                        ) : <AddHint>Add to release</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="w-56">
                        <DropdownMenuItem className="cursor-pointer gap-2 text-muted-foreground" onSelect={() => setRelease('')}>
                          No release
                          <Tick on={!release} />
                        </DropdownMenuItem>
                        {availableReleases.map((r) => (
                          <DropdownMenuItem key={r.id} className="cursor-pointer gap-2" onSelect={() => setRelease(r.id)}>
                            <Rocket aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            {r.name}
                            <Tick on={release === r.id} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Groups">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Groups</SrName>
                        {selectedGroups.length ? (
                          <span className="truncate">{selectedGroups.map((g) => g.name).join(', ')}</span>
                        ) : <AddHint>Add to group</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="max-h-[320px] w-60 overflow-y-auto">
                        {availableGroups.length === 0 && <DropdownMenuItem disabled>No groups in this project</DropdownMenuItem>}
                        {availableGroups.map((g) => (
                          <DropdownMenuItem key={g.id} className="cursor-pointer gap-2" onSelect={(e) => { keepOpen(e); toggle(groups, setGroups, g.id); }}>
                            <span aria-hidden style={{ width: g.depth * 14 }} className="shrink-0" />
                            <span className="truncate">{g.name}</span>
                            <Tick on={groups.includes(g.id)} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>

                  <PropRow label="Folders">
                    <DropdownMenu onOpenChange={trackMenu}>
                      <DropdownMenuTrigger className={propValue}>
                        <SrName>Folders</SrName>
                        {folders.length ? (
                          <span className="inline-flex items-center gap-1.5">
                            <Folder aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            {folders.length} folder{folders.length === 1 ? '' : 's'}
                          </span>
                        ) : <AddHint>Attach folders</AddHint>}
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start" className="max-h-[320px] w-64 overflow-y-auto">
                        {availableFolders.length === 0 && <DropdownMenuItem disabled>No folders in this project</DropdownMenuItem>}
                        {availableFolders.map((f) => (
                          <DropdownMenuItem key={f.id} className="cursor-pointer gap-2" onSelect={(e) => { keepOpen(e); toggle(folders, setFolders, f.id); }}>
                            <Folder aria-hidden className="h-4 w-4 shrink-0 text-muted-foreground" />
                            <span className="truncate">{f.name}</span>
                            <Tick on={folders.includes(f.id)} />
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </PropRow>
                </div>
              </section>
            </div>

            {error && (
              <p role="alert" className="mx-5 mb-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[12.5px] text-red-800 dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300">
                {error}
              </p>
            )}

            <footer className="flex shrink-0 items-center gap-2 border-t border-border px-4 py-3">
              <button
                type="button"
                role="switch"
                aria-checked={createAnother}
                onClick={() => setCreateAnother((v) => !v)}
                className="inline-flex items-center gap-2 rounded-md px-1 py-1 text-[12.5px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                <span aria-hidden className={cn('relative h-4 w-7 rounded-full transition-colors', createAnother ? 'bg-primary' : 'bg-foreground/20')}>
                  <span className={cn('absolute top-0.5 h-3 w-3 rounded-full bg-white shadow transition-[left]', createAnother ? 'left-3.5' : 'left-0.5')} />
                </span>
                Create another
              </button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="ml-auto h-8"
                onClick={() => { clearAll(); onOpenChange(false); }}
              >
                Cancel
              </Button>
              <Button type="button" size="sm" className="h-8 gap-2" disabled={saving} onClick={submit} aria-keyshortcuts="Meta+Enter Control+Enter">
                {saving ? 'Creating…' : 'Create issue'}
                <kbd aria-hidden className="rounded border border-white/25 bg-white/15 px-1 font-sans text-[10.5px] font-semibold leading-4">
                  {mod}↵
                </kbd>
              </Button>
            </footer>
          </>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
