'use client';

import { useQuery, type QueryKey, type UseQueryOptions } from '@tanstack/react-query';
import { apiFetch } from './use-api';

/**
 * Thin bridge between `apiFetch` (the transport) and TanStack Query (the data layer).
 *
 * `apiFetch` keeps doing auth/token handling and the actual HTTP; TanStack Query owns
 * caching, dedup, loading/error state, and invalidation. Use this for reads:
 *
 *   const { data, isLoading } = useApiQuery(queryKeys.docs.list(owner, repo),
 *                                           `/repos/${owner}/${repo}/documents`);
 *
 * Pass `path = null` to disable the query (e.g. before an id is known); it maps to
 * TanStack's `enabled: false`. Writes use `useMutation` directly with `apiFetch` in the
 * mutationFn and `queryClient.invalidateQueries({ queryKey })` on success.
 */
export function useApiQuery<T>(
  key: QueryKey,
  path: string | null,
  options?: Omit<UseQueryOptions<T, Error, T, QueryKey>, 'queryKey' | 'queryFn'>,
) {
  return useQuery<T, Error, T, QueryKey>({
    queryKey: key,
    queryFn: () => apiFetch<T>(path as string),
    enabled: path !== null && (options?.enabled ?? true),
    ...options,
  });
}
