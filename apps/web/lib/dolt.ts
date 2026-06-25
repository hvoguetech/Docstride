/**
 * Dolt (Beads) database client.
 * All project data reads from Dolt — single source of truth.
 * Falls back to our FastAPI backend which queries Dolt via CLI.
 */

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:4000';

/**
 * Query Dolt via our backend's beads endpoints.
 * The backend reads from Dolt directly (embedded or server mode).
 */
export async function doltQuery<T = any>(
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
    // Auto-login
    try {
      const loginRes = await fetch(`${API_URL}/api/v1/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email: 'alice@example.com', password: 'password123' }),
      });
      if (loginRes.ok) {
        const data = await loginRes.json();
        if (typeof window !== 'undefined') {
          localStorage.setItem('authToken', data.access_token);
        }
        // Retry
        headers['Authorization'] = `Bearer ${data.access_token}`;
        const retry = await fetch(`${API_URL}/api/v1/repos/${owner}/${repo}/tasks${endpoint}`, {
          ...options,
          headers,
        });
        if (retry.ok) return retry.json();
      }
    } catch {}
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
 * Get specs (epic beads) from Dolt
 */
export async function getSpecs(owner: string, repo: string) {
  // Use the mappings endpoint which returns beads with external_ref
  const mappings = await doltQuery(owner, repo, '/mappings');
  return mappings;
}

/**
 * Get releases (epic beads with due dates)
 */
export async function getReleases(owner: string, repo: string) {
  // Epic beads that have due_at set are releases
  const queue = await doltQuery(owner, repo, '/queue');
  return queue;
}

/**
 * Get agent work tree for an issue
 */
export async function getWorkTree(owner: string, repo: string, issueNumber: number) {
  const { apiFetch } = await import('./use-api');
  return apiFetch(`/repos/${owner}/${repo}/agent/work-tree?issue_number=${issueNumber}`);
}

/**
 * Get activity log from Dolt events table
 */
export async function getActivity(owner: string, repo: string, beadId?: string, limit = 30) {
  const params = new URLSearchParams();
  if (beadId) params.set('bead_id', beadId);
  params.set('limit', String(limit));
  return doltQuery(owner, repo, `/activity?${params}`);
}

/**
 * Get bead details
 */
export async function getBead(owner: string, repo: string, beadId: string) {
  return doltQuery(owner, repo, `/${beadId}`);
}

/**
 * Check Beads availability
 */
export async function checkBeadsStatus(owner: string, repo: string) {
  return doltQuery<{ available: boolean; message: string }>(owner, repo, '/status');
}