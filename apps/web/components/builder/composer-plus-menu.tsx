'use client';

/**
 * ComposerPlusMenu — the "+" context menu for a chat composer (parity with the Builder's spec
 * composer, atlas #580): add skills, upload files/folders, Claude Design artifacts, import a
 * connector item (Jira/Linear) or GitHub repo, and reference a workspace doc. Self-contained and
 * workspace-scoped; each action either uploads to the workspace or inserts a short reference into
 * the host composer via ``onInsert``. Used by SessionChat (the Builder's "New chat"); the spec
 * composer keeps its own richer inline menu.
 */

import { useEffect, useRef, useState, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { apiFetch, getToken, API_URL } from '@/lib/use-api';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem,
  DropdownMenuSub, DropdownMenuSubTrigger, DropdownMenuSubContent, DropdownMenuSeparator,
} from '@/components/ui/dropdown-menu';
import { Plus, Puzzle, Upload, Folder, Sparkles, Plug, GitBranch, FileText, Check, Search } from 'lucide-react';
import { toast } from 'sonner';

type Skill = { slug: string; name: string; description?: string };
type Conn = { id?: string; connector_key?: string; piece_name?: string };
type Doc = { id: string; title: string; product_id?: string | null };

const CONNECTORS = [{ key: 'jira', label: 'Jira' }, { key: 'linear', label: 'Linear' }];
const CONN_HINT: Record<string, string> = { jira: 'PROJ-123', linear: 'ENG-42' };

export function ComposerPlusMenu({
  workspaceSlug, onInsert, onImportRepo, disabled,
  header, onAttachDoc, onOpenDocsPicker, docsEnabled = true, onUploaded,
  selectedSkillSlugs, onToggleSkill, onSearchSpecs, productId,
}: {
  workspaceSlug: string;
  // When the chat is scoped to a Product, its docs are grouped first in the "Docs in workspace" list
  // (product-first grounding, atlas — Flow 2). null/undefined → a flat workspace doc list.
  productId?: string | null;
  onInsert: (text: string) => void;
  onImportRepo?: () => void;
  disabled?: boolean;
  // If set, adds an "Ask across all specs" item that opens the workspace-wide spec search (a second
  // entry point to WorkspaceSearchDialog, alongside the Builder library's ✨ button). Opt-in: composers
  // that don't pass it (e.g. the spec composer) don't show the item. Scope stays distinct from chat.
  onSearchSpecs?: () => void;
  // Skills selected for the run (atlas #634 P2). When onToggleSkill is set, the Skills menu toggles
  // selection (chips shown by the host) + delivers the skills to the agent, instead of inserting a
  // text hint. selectedSkillSlugs drives the checkmarks.
  selectedSkillSlugs?: string[];
  onToggleSkill?: (skill: { slug: string; name: string }) => void;
  // Report successfully uploaded files so the host can show them as chips + ground the agent on them
  // (atlas #623). ``documentId`` is set when the file was parsed into a readable reference Document
  // (the agent can read it); absent for a plain, non-parseable file (chip only).
  onUploaded?: (files: { id: string; name: string; documentId?: string }[]) => void;
  // Spec composer injects its spec-only items (New spec / Specs switcher) at the top of the menu.
  header?: ReactNode;
  // How to attach a doc (connector import + the built-in docs list). Default inserts a reference
  // line; the spec composer passes its ref-grounding setRefs so generation is grounded on it.
  onAttachDoc?: (doc: { id: string; title: string }) => void;
  // If set, the "Docs in workspace" item calls this (e.g. the spec composer's @-mention picker)
  // instead of the built-in doc-list submenu.
  onOpenDocsPicker?: () => void;
  docsEnabled?: boolean;
}) {
  const router = useRouter();
  const attach = onAttachDoc ?? ((d: { id: string; title: string }) => onInsert(`Reference doc: "${d.title || 'Untitled'}".`));
  const [skills, setSkills] = useState<Skill[]>([]);
  const [conns, setConns] = useState<Conn[]>([]);
  const [docs, setDocs] = useState<Doc[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);
  const folderRef = useRef<HTMLInputElement>(null);
  const artifactRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!workspaceSlug) { setSkills([]); setConns([]); setDocs([]); return; }
    let cancelled = false;
    apiFetch<Skill[]>(`/workspaces/${workspaceSlug}/skills`)
      .then((r) => { if (!cancelled) setSkills(Array.isArray(r) ? r : []); }).catch(() => {});
    apiFetch<{ connections?: Conn[] }>(`/workspaces/${workspaceSlug}/connections`)
      .then((r) => { if (!cancelled) setConns(Array.isArray(r?.connections) ? r.connections : []); }).catch(() => {});
    apiFetch<{ documents?: Doc[] }>(`/workspaces/${workspaceSlug}/documents`)
      .then((r) => { if (!cancelled) setDocs(Array.isArray(r?.documents) ? r.documents : []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [workspaceSlug]);

  const connFor = (key: string) =>
    conns.find((c) => `${c.connector_key || ''} ${c.piece_name || ''}`.toLowerCase().includes(key));

  // Poll a document's async parse (atlas #649) until it's ready to ground on. Resolves true when ready,
  // false when the parse failed; on timeout we attach anyway (the parse may still complete).
  async function waitParsed(documentId: string, name: string): Promise<boolean> {
    for (let i = 0; i < 40; i++) {   // ~60s
      try {
        const s = await apiFetch<{ status: string; error?: string }>(
          `/workspaces/${workspaceSlug}/documents/${documentId}/parse-status`);
        if (s.status === 'ready') return true;
        if (s.status === 'failed') { toast.error(`Couldn't read “${name}”${s.error ? `: ${s.error}` : ''}`); return false; }
      } catch { /* transient — keep polling */ }
      await new Promise((r) => setTimeout(r, 1500));
    }
    return true;
  }

  const MAX_DOC_BYTES = 5 * 1024 * 1024;

  async function upload(files: FileList | null, asDocument = false) {
    if (!files || !files.length || !workspaceSlug) return;
    const token = getToken();
    const auth: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    const done: { id: string; name: string; documentId?: string }[] = [];
    let readable = 0;
    for (const file of Array.from(files)) {
      if (file.size > MAX_DOC_BYTES) { toast.error(`“${file.name}” is over 5 MB — please upload a smaller file.`); continue; }
      // Prefer ingesting as a READABLE reference Document so the agent can read it; fall back to a
      // plain workspace file when the type isn't parseable (415/422). Parsing is async (#649): we wait
      // for it to finish before attaching, so the agent never grounds on a half-parsed doc.
      if (asDocument) {
        const fd = new FormData();
        fd.append('file', file);
        try {
          const r = await fetch(`${API_URL}/api/v1/workspaces/${workspaceSlug}/documents/from-upload`,
            { method: 'POST', headers: auth, body: fd });
          if (r.ok) {
            const j = await r.json().catch(() => null);
            if (j?.id) {
              const ready = (j.status && j.status !== 'ready') ? await waitParsed(j.id, j.title || file.name) : true;
              if (ready) { done.push({ id: j.id, name: j.title || file.name, documentId: j.id }); readable += 1; }
              continue;
            }
          } else if (r.status === 413) {
            toast.error(`“${file.name}” is over 5 MB.`); continue;
          } else if (r.status !== 415 && r.status !== 422) {
            continue;   // a real error, not "unreadable" — don't double-post as a plain file
          }
        } catch { /* fall through to a plain upload */ }
      }
      const fd = new FormData();
      fd.append('file', file);
      try {
        const r = await fetch(`${API_URL}/api/v1/workspaces/${workspaceSlug}/files`,
          { method: 'POST', headers: auth, body: fd });
        if (r.ok) {
          const j = await r.json().catch(() => null);
          done.push({ id: j?.id || '', name: j?.name || file.name });
        }
      } catch { /* skip this file */ }
    }
    [fileRef, folderRef, artifactRef].forEach((r) => { if (r.current) r.current.value = ''; });
    if (done.length) {
      onUploaded?.(done);   // surface names above the composer + let the host ground on readable ones
      toast.success(`Uploaded ${done.length} file${done.length === 1 ? '' : 's'}${readable ? ` — ${readable} readable by the agent` : ''}`);
    } else {
      toast.error('Upload failed');
    }
  }

  async function importConnectorItem(c: { key: string; label: string }) {
    if (!workspaceSlug) return;
    const conn = connFor(c.key);
    if (!conn?.id) { router.push(`/workspaces/${workspaceSlug}/connections`); return; }
    const key = window.prompt(`${c.label} — ${CONN_HINT[c.key] || 'item key'}`)?.trim();
    if (!key) return;
    try {
      const r = await apiFetch<{ document_id: string; title: string }>(
        `/workspaces/${workspaceSlug}/connections/${conn.id}/import-item`,
        { method: 'POST', body: JSON.stringify({ key }) });
      attach({ id: r.document_id, title: r.title });
      toast.success(`Attached ${r.title}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Could not import that item');
    }
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="outline" size="icon" title="Add skills, files, connectors, or docs" disabled={disabled}>
            <Plus className="h-4 w-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="start" side="top" className="w-56">
          {header && (<>{header}<DropdownMenuSeparator /></>)}
          <DropdownMenuSub>
            <DropdownMenuSubTrigger className="gap-2"><Puzzle className="h-4 w-4" /> Skills</DropdownMenuSubTrigger>
            <DropdownMenuSubContent className="max-h-64 overflow-y-auto">
              {skills.length ? skills.map((s) => {
                const selected = !!selectedSkillSlugs?.includes(s.slug);
                return (
                  <DropdownMenuItem key={s.slug} className="gap-2"
                    onSelect={(e) => {
                      // onSelect (not onClick) is Radix's reliable menu action; preventDefault keeps
                      // the menu OPEN so the checkmark toggles live as you (de)select (atlas #634).
                      if (onToggleSkill) { e.preventDefault(); onToggleSkill({ slug: s.slug, name: s.name }); }
                      else onInsert(`Use the "${s.name}" skill.`);
                    }}>
                    {onToggleSkill && (
                      <span className={`flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-[3px] border ${selected ? 'border-primary bg-primary text-primary-foreground' : 'border-muted-foreground/40'}`}>
                        {selected && <Check className="h-3 w-3" />}
                      </span>
                    )}
                    <span className="truncate">{s.name}</span>
                  </DropdownMenuItem>
                );
              }) : <DropdownMenuItem disabled>No skills in this workspace</DropdownMenuItem>}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
          <DropdownMenuItem className="gap-2" disabled={!workspaceSlug} onClick={() => fileRef.current?.click()}>
            <Upload className="h-4 w-4" /> Upload file
          </DropdownMenuItem>
          <DropdownMenuItem className="gap-2" disabled={!workspaceSlug} onClick={() => folderRef.current?.click()}>
            <Folder className="h-4 w-4" /> Upload folder
          </DropdownMenuItem>
          <DropdownMenuItem className="gap-2" disabled={!workspaceSlug} onClick={() => artifactRef.current?.click()}>
            <Sparkles className="h-4 w-4" /> Claude Design
          </DropdownMenuItem>
          <DropdownMenuSub>
            <DropdownMenuSubTrigger className="gap-2"><Plug className="h-4 w-4" /> Connectors</DropdownMenuSubTrigger>
            <DropdownMenuSubContent>
              {CONNECTORS.map((c) => (
                <DropdownMenuItem key={c.key} className="gap-2" disabled={!workspaceSlug}
                  onClick={() => importConnectorItem(c)}>
                  {c.label}
                  {connFor(c.key)
                    ? <Check className="ml-auto h-3.5 w-3.5 text-emerald-600" />
                    : <span className="ml-auto text-[10px] text-muted-foreground">connect</span>}
                </DropdownMenuItem>
              ))}
              <DropdownMenuItem className="gap-2" disabled={!onImportRepo} onClick={() => onImportRepo?.()}>
                <GitBranch className="h-4 w-4" /> GitHub
                <span className="ml-auto text-[10px] text-muted-foreground">import repo</span>
              </DropdownMenuItem>
            </DropdownMenuSubContent>
          </DropdownMenuSub>
          <DropdownMenuSeparator />
          {onOpenDocsPicker ? (
            <DropdownMenuItem className="gap-2" disabled={!docsEnabled} onClick={onOpenDocsPicker}>
              <FileText className="h-4 w-4" /> Docs in workspace
            </DropdownMenuItem>
          ) : (
            <DropdownMenuSub>
              <DropdownMenuSubTrigger className="gap-2"><FileText className="h-4 w-4" /> Docs in workspace</DropdownMenuSubTrigger>
              <DropdownMenuSubContent className="max-h-72 w-64 overflow-y-auto">
                {docs.length ? (() => {
                  // Product-first: in a product-scoped chat, this product's docs lead the list.
                  const prod = productId ? docs.filter((d) => d.product_id === productId) : [];
                  const rest = productId ? docs.filter((d) => d.product_id !== productId) : docs;
                  const row = (d: Doc) => (
                    <DropdownMenuItem key={d.id} className="gap-2"
                      onClick={() => attach({ id: d.id, title: d.title })}>
                      <span className="truncate">{d.title || 'Untitled'}</span>
                    </DropdownMenuItem>
                  );
                  return (
                    <>
                      {prod.length > 0 && (
                        <>
                          <DropdownMenuItem disabled className="text-[10px] font-semibold uppercase tracking-wide text-muted-foreground opacity-100">This product</DropdownMenuItem>
                          {prod.map(row)}
                          {rest.length > 0 && <DropdownMenuSeparator />}
                        </>
                      )}
                      {rest.map(row)}
                    </>
                  );
                })() : <DropdownMenuItem disabled>No documents in this workspace</DropdownMenuItem>}
              </DropdownMenuSubContent>
            </DropdownMenuSub>
          )}
          {onSearchSpecs && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem className="gap-2" onClick={onSearchSpecs}>
                <Search className="h-4 w-4" /> Ask across all specs
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <input ref={fileRef} type="file" className="hidden" onChange={(e) => upload(e.target.files, true)} />
      <input ref={folderRef} type="file" multiple className="hidden"
             {...({ webkitdirectory: '', directory: '' } as any)} onChange={(e) => upload(e.target.files)} />
      <input ref={artifactRef} type="file" multiple className="hidden" onChange={(e) => upload(e.target.files)} />
    </>
  );
}
