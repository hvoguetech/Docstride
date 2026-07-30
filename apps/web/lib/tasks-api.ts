/**
 * Task API client — a thin fetch wrapper over the backend's repo-scoped
 * `/repos/{owner}/{repo}/tasks…` endpoints (Postgres-backed).
 *
 * (Formerly the "Dolt/Beads" client. Dolt was retired in the Postgres
 * consolidation — the storage went, the name lingered; this is the rename.)
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

/**
 * Query the backend's repo-scoped `/tasks` endpoints.
 */
export async function tasksQuery<T = any>(
  owner: string,
  repo: string,
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  // Get auth token
  const token = typeof window !== 'undefined' ? localStorage.getItem('authToken') : null;

  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const res = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/tasks${endpoint}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    // No silent demo auto-login: signing the caller in as alice@example.com here
    // would hand any unauthenticated visitor alice's tasks. Drop the session via
    // /logout (clears the httpOnly cookie too — see lib/use-api.clearSessionAndRedirect),
    // otherwise the still-valid cookie bounces a token-less client back into the app.
    if (typeof window !== 'undefined') {
      localStorage.removeItem('authToken');
      localStorage.removeItem('refreshToken');
      const path = window.location.pathname;
      if (path !== '/login' && path !== '/logout') window.location.href = '/logout';
    }
    throw new Error('Unauthorized');
  }

  if (res.status === 204) return undefined as T;
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `Error ${res.status}`);
  }
  return res.json();
}

/**
 * Get specs (epic tasks) via the task API.
 */
export async function getSpecs(owner: string, repo: string) {
  // Use the mappings endpoint which returns tasks with external_ref
  const mappings = await tasksQuery(owner, repo, '/mappings');
  return mappings;
}

/**
 * Get releases (epic tasks with due dates).
 */
export async function getReleases(owner: string, repo: string) {
  // Epic tasks that have due_at set are releases
  const queue = await tasksQuery(owner, repo, '/queue');
  return queue;
}

/**
 * Get the agent work tree for an issue.
 */
export async function getWorkTree(owner: string, repo: string, issueNumber: number) {
  const { apiFetch } = await import('./use-api');
  return apiFetch(`/repos/${owner}/${repo}/agent/work-tree?issue_number=${issueNumber}`);
}

/**
 * Get the activity log from the task API.
 */
export async function getActivity(owner: string, repo: string, taskId?: string, limit = 30) {
  const params = new URLSearchParams();
  if (taskId) params.set('bead_id', taskId);
  params.set('limit', String(limit));
  return tasksQuery(owner, repo, `/activity?${params}`);
}

/**
 * Get task details.
 */
export async function getTask(owner: string, repo: string, taskId: string) {
  return tasksQuery(owner, repo, `/${taskId}`);
}

/**
 * Check task-API availability.
 */
export async function checkTasksStatus(owner: string, repo: string) {
  return tasksQuery<{ available: boolean; message: string }>(owner, repo, '/status');
}
