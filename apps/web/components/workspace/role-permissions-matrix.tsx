'use client';

// Role → permissions matrix for a workspace: what each role (including agent keys) can do per
// resource — R(ead)·C(reate)·U(pdate)·D(elete). Owners can edit per-workspace; invariant cells
// (required for the workspace to stay manageable) are locked on. Backed by GET/PUT
// /workspaces/{slug}/roles. Lives on the workspace "Roles" tab.

import { useState } from 'react';
import { apiFetch, useApi } from '@/lib/use-api';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { ShieldCheck, Pencil, Loader2 } from 'lucide-react';

interface RolesResponse {
  roles: { role: string; permissions: Record<string, string[]> }[];
  resources: string[];
  actions: string[];
  invariants?: Record<string, Record<string, string[]>>;
  is_owner?: boolean;
}

// Short labels for the action columns in the permissions matrix.
const ACTION_LABEL: Record<string, string> = {
  read: 'R',
  create: 'C',
  update: 'U',
  delete: 'D',
};

// Friendly row labels for multi-word resources (others fall back to the key with underscores → spaces).
const RESOURCE_LABEL: Record<string, string> = {
  document_templates: 'Document templates',
};

type PermState = Record<string, Record<string, Set<string>>>;

function toPermState(roles: RolesResponse['roles']): PermState {
  const s: PermState = {};
  for (const r of roles) {
    s[r.role] = {};
    for (const [res, acts] of Object.entries(r.permissions)) {
      s[r.role][res] = new Set(acts);
    }
  }
  return s;
}

export function RolePermissionsMatrix({ slug }: { slug: string }) {
  const { data, loading, error, refetch } = useApi<RolesResponse>(`/workspaces/${slug}/roles`);

  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<PermState>({});
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const isOwner = !!data?.is_owner;
  const invariants = data?.invariants || {};

  function isLocked(role: string, res: string, act: string): boolean {
    return (invariants[role]?.[res] || []).includes(act);
  }

  function startEdit() {
    if (!data) return;
    setDraft(toPermState(data.roles));
    setSaveError(null);
    setEditing(true);
  }

  function toggle(role: string, res: string, act: string) {
    if (isLocked(role, res, act)) return; // invariant cells can't be turned off
    setDraft((prev) => {
      const next: PermState = { ...prev, [role]: { ...prev[role] } };
      const set = new Set(next[role][res]);
      set.has(act) ? set.delete(act) : set.add(act);
      next[role][res] = set;
      return next;
    });
  }

  async function save() {
    setSaving(true);
    setSaveError(null);
    try {
      const roles: Record<string, Record<string, string[]>> = {};
      for (const [role, byRes] of Object.entries(draft)) {
        roles[role] = {};
        for (const [res, acts] of Object.entries(byRes)) {
          roles[role][res] = Array.from(acts);
        }
      }
      await apiFetch(`/workspaces/${slug}/roles`, { method: 'PUT', body: JSON.stringify({ roles }) });
      setEditing(false);
      await refetch();
    } catch (e: any) {
      setSaveError(e.message || 'Failed to save permissions');
    } finally {
      setSaving(false);
    }
  }

  // The matrix we render from: live data when viewing, draft when editing.
  const viewState: PermState | null = data ? (editing ? draft : toPermState(data.roles)) : null;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-4">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <ShieldCheck className="h-4 w-4" /> Role permissions
            </CardTitle>
            <CardDescription>
              What each role can do per resource — R(ead) · C(reate) · U(pdate) · D(elete).
              {isOwner && ' As the owner, you can tailor these for this workspace.'}
            </CardDescription>
          </div>
          {isOwner && !loading && data && (
            editing ? (
              <div className="flex items-center gap-2 shrink-0">
                <Button variant="ghost" size="sm" onClick={() => setEditing(false)} disabled={saving}>
                  Cancel
                </Button>
                <Button size="sm" onClick={save} disabled={saving}>
                  {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Save'}
                </Button>
              </div>
            ) : (
              <Button variant="outline" size="sm" className="shrink-0" onClick={startEdit}>
                <Pencil className="h-3.5 w-3.5 mr-1" /> Edit
              </Button>
            )
          )}
        </div>
      </CardHeader>
      <CardContent>
        {loading ? (
          <div className="py-8 flex justify-center">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : error || !data || !viewState ? (
          <p className="text-sm text-red-600 py-2">{error || 'Failed to load role permissions'}</p>
        ) : (
          <>
            {saveError && <p className="text-sm text-red-600 mb-3">{saveError}</p>}
            <div className="overflow-x-auto">
              <table className="w-full text-sm border-collapse">
                <thead>
                  <tr className="border-b bg-muted text-[11px] uppercase tracking-wide text-muted-foreground">
                    <th className="text-left font-medium py-2 pr-4">Resource</th>
                    {data.roles.map((r) => (
                      <th key={r.role} className="text-left font-medium py-2 px-3 capitalize">
                        {r.role}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {data.resources.map((res) => (
                    <tr key={res} className="border-b last:border-0">
                      <td className="py-2 pr-4 font-medium capitalize text-muted-foreground">{RESOURCE_LABEL[res] ?? res.replace(/_/g, ' ')}</td>
                      {data.roles.map((r) => (
                        <td key={r.role} className="py-2 px-3">
                          <div className="flex gap-1">
                            {data.actions.map((act) => {
                              const on = viewState[r.role]?.[res]?.has(act) ?? false;
                              const locked = isLocked(r.role, res, act);
                              const base =
                                'inline-flex h-5 w-5 items-center justify-center rounded text-[10px] font-semibold';
                              const tone = on
                                ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300'
                                : 'bg-muted text-muted-foreground/40';
                              const label = ACTION_LABEL[act] ?? act[0].toUpperCase();

                              if (editing) {
                                return (
                                  <button
                                    key={act}
                                    type="button"
                                    onClick={() => toggle(r.role, res, act)}
                                    disabled={locked}
                                    title={
                                      locked
                                        ? `${act} (required — can't be removed)`
                                        : `Click to ${on ? 'disable' : 'enable'} ${act}`
                                    }
                                    className={`${base} ${tone} ${
                                      locked ? 'ring-1 ring-inset ring-emerald-400 cursor-not-allowed' : 'cursor-pointer hover:opacity-80'
                                    }`}
                                  >
                                    {label}
                                  </button>
                                );
                              }
                              return (
                                <span
                                  key={act}
                                  title={`${act}${on ? '' : ' (not allowed)'}`}
                                  className={`${base} ${tone}`}
                                >
                                  {label}
                                </span>
                              );
                            })}
                          </div>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {editing && (
              <p className="text-xs text-muted-foreground mt-3">
                Cells with a green outline are required for the workspace to stay manageable and can&apos;t be removed.
                Changes apply only to <span className="font-medium">{slug}</span>.
              </p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
