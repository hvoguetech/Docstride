'use client';

// Data layer for the Types surfaces — queries (types list + sets) and the write actions that back
// the index, editor, and dialogs. Set ACTIVATION reuses the existing /workflow endpoint; set
// CONTENTS (members + starred default) use the new /type-sets endpoints.

import { useApiQuery } from '@/lib/api-query';
import { apiFetch } from '@/lib/use-api';
import { useQueryClient } from '@tanstack/react-query';
import type { TemplateStructure, TypeSetsResponse } from './type-structure';

export const typeKeys = {
  types: (slug: string) => ['ws-doc-templates', slug] as const,
  sets: (slug: string) => ['ws-type-sets', slug] as const,
  workflow: (slug: string) => ['ws-workflow', slug] as const,
};

export function useTypes(slug: string) {
  return useApiQuery<TemplateStructure[]>(typeKeys.types(slug), `/workspaces/${slug}/document-templates`);
}

export function useTypeSets(slug: string) {
  return useApiQuery<TypeSetsResponse>(typeKeys.sets(slug), `/workspaces/${slug}/type-sets`);
}

export function useTypeActions(slug: string) {
  const qc = useQueryClient();
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: typeKeys.types(slug) });
    qc.invalidateQueries({ queryKey: typeKeys.sets(slug) });
    qc.invalidateQueries({ queryKey: typeKeys.workflow(slug) });
  };
  const enc = encodeURIComponent;
  return {
    invalidate,
    changeSet: (workflowSlug: string) =>
      apiFetch(`/workspaces/${slug}/workflow`, { method: 'PUT', body: JSON.stringify({ slug: workflowSlug }) }),
    addMember: (workflowSlug: string, categorySlug: string) =>
      apiFetch(`/workspaces/${slug}/type-sets/${enc(workflowSlug)}/members`,
        { method: 'POST', body: JSON.stringify({ category_slug: categorySlug }) }),
    removeMember: (workflowSlug: string, categorySlug: string) =>
      apiFetch(`/workspaces/${slug}/type-sets/${enc(workflowSlug)}/members/${enc(categorySlug)}`,
        { method: 'DELETE' }),
    makeDefault: (workflowSlug: string, categorySlug: string) =>
      apiFetch(`/workspaces/${slug}/type-sets/${enc(workflowSlug)}/default`,
        { method: 'PUT', body: JSON.stringify({ category_slug: categorySlug }) }),
    saveStructure: (categorySlug: string, bodyMd: string) =>
      apiFetch(`/workspaces/${slug}/document-templates/${enc(categorySlug)}`,
        { method: 'PUT', body: JSON.stringify({ body_md: bodyMd }) }),
    createType: (payload: { name: string; default_context_type: string; body_md: string }) =>
      apiFetch<TemplateStructure>(`/workspaces/${slug}/document-templates`,
        { method: 'POST', body: JSON.stringify(payload) }),
    resetType: (categorySlug: string) =>
      apiFetch(`/workspaces/${slug}/document-templates/${enc(categorySlug)}`, { method: 'DELETE' }),
    deleteCategory: (categoryId: string) =>
      apiFetch(`/workspaces/${slug}/document-categories/${enc(categoryId)}`, { method: 'DELETE' }),
    // Retrieval bucket lives on the workspace category — editable only for custom types (built-ins
    // have no category row; their bucket is fixed in code).
    changeBucket: (categoryId: string, contextType: string) =>
      apiFetch(`/workspaces/${slug}/document-categories/${enc(categoryId)}`,
        { method: 'PATCH', body: JSON.stringify({ default_context_type: contextType }) }),
    renameCategory: (categoryId: string, name: string) =>
      apiFetch(`/workspaces/${slug}/document-categories/${enc(categoryId)}`,
        { method: 'PATCH', body: JSON.stringify({ name }) }),
  };
}
