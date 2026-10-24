/**
 * API client for communicating with the FastAPI backend
 */

// Server-side (server components / actions) may need a different address than the browser:
// under docker compose, localhost:4000 inside the web container is the web container itself,
// so API_INTERNAL_URL (e.g. http://api:4000) takes precedence when not running in a browser.
const API_BASE_URL =
  (typeof window === 'undefined' && process.env.API_INTERNAL_URL) ||
  process.env.NEXT_PUBLIC_API_URL ||
  'http://localhost:4000';
const API_V1 = '/api/v1';

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'DELETE' | 'PUT';
  body?: any;
  headers?: Record<string, string>;
  token?: string;
}

class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public response?: any
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

async function makeRequest<T>(endpoint: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, headers = {}, token } = options;

  const url = `${API_BASE_URL}${API_V1}${endpoint}`;

  // Set default headers
  const defaultHeaders: Record<string, string> = {
    'Content-Type': 'application/json',
    ...headers,
  };

  // Add authorization header if token is provided
  if (token) {
    defaultHeaders['Authorization'] = `Bearer ${token}`;
  }

  const requestInit: RequestInit = {
    method,
    headers: defaultHeaders,
    credentials: 'include', // Include cookies for session management
  };

  // Add body for non-GET requests
  if (body && method !== 'GET') {
    requestInit.body = JSON.stringify(body);
  }

  try {
    const response = await fetch(url, requestInit);

    // Handle non-JSON responses (like 204 No Content)
    if (response.status === 204) {
      return undefined as T;
    }

    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      throw new ApiError(
        data.message || data.detail || `HTTP Error ${response.status}`,
        response.status,
        data
      );
    }

    return data as T;
  } catch (error) {
    if (error instanceof ApiError) {
      throw error;
    }
    throw new ApiError('Network error', 0, { originalError: error });
  }
}

// Get auth token from localStorage or cookies
function getAuthToken(): string | null {
  if (typeof window === 'undefined') return null;

  // Try to get from localStorage first
  const token = localStorage.getItem('authToken');
  if (token) return token;

  // Fallback to checking cookies (for server-side requests)
  return null;
}

// Auth API
export const authApi = {
  register: (data: { username: string; email: string; password: string }) =>
    makeRequest<{ access_token: string; token_type: string; user: any }>('/auth/register', {
      method: 'POST',
      body: data,
    }),

  login: (data: { username: string; password: string }) =>
    makeRequest<{ access_token: string; token_type: string; user: any }>('/auth/login', {
      method: 'POST',
      body: data,
    }),

  me: (token?: string) =>
    makeRequest<any>('/auth/me', {
      token: token || getAuthToken()!,
    }),

  logout: (token?: string) =>
    makeRequest<{ message: string }>('/auth/logout', {
      method: 'POST',
      token: token || getAuthToken()!,
    }),
};

// Repositories API
export const repositoriesApi = {
  list: (params: { skip?: number; limit?: number; search?: string } = {}) => {
    const searchParams = new URLSearchParams();
    if (params.skip !== undefined) searchParams.append('skip', String(params.skip));
    if (params.limit !== undefined) searchParams.append('limit', String(params.limit));
    if (params.search) searchParams.append('search', params.search);

    return makeRequest<{ repositories: any[]; total: number }>(`/repos?${searchParams}`, {
      token: getAuthToken()!,
    });
  },

  get: (owner: string, repo: string) =>
    makeRequest<any>(`/repos/${owner}/${repo}`, {
      token: getAuthToken()!,
    }),

  create: (data: { name: string; description?: string; visibility?: string }) =>
    makeRequest<any>('/repos', {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  update: (owner: string, repo: string, data: { name?: string; description?: string; visibility?: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  delete: (owner: string, repo: string) =>
    makeRequest<void>(`/repos/${owner}/${repo}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),
};

// Issues API
export const issuesApi = {
  list: (owner: string, repo: string, params: {
    skip?: number;
    limit?: number;
    state?: string;
    labels?: string[];
    assignee?: string;
    milestone?: string;
    group?: string;
    release?: string;
    search?: string;
  } = {}) => {
    const searchParams = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        if (Array.isArray(value)) {
          value.forEach(v => searchParams.append(key, v));
        } else {
          searchParams.append(key, String(value));
        }
      }
    });

    return makeRequest<{ issues: any[]; total: number }>(`/repos/${owner}/${repo}/issues?${searchParams}`, {
      token: getAuthToken()!,
    });
  },

  get: (owner: string, repo: string, number: number) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues/${number}`, {
      token: getAuthToken()!,
    }),

  create: (owner: string, repo: string, data: {
    title: string;
    body?: string;
    priority?: string;
    label_ids?: string[];
    assignee_ids?: string[];
    milestone_id?: string;
    release_id?: string;
    group_ids?: string[];
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  update: (owner: string, repo: string, number: number, data: {
    title?: string;
    body?: string;
    state?: string;
    priority?: string;
    label_ids?: string[];
    assignee_ids?: string[];
    milestone_id?: string;
    release_id?: string;
    group_ids?: string[];
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues/${number}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  // Labels
  listLabels: (owner: string, repo: string) =>
    makeRequest<any[]>(`/repos/${owner}/${repo}/issues/labels`, {
      token: getAuthToken()!,
    }),

  createLabel: (owner: string, repo: string, data: { name: string; description?: string; color: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues/labels`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  // Milestones
  listMilestones: (owner: string, repo: string, state?: string) => {
    const searchParams = state ? `?state=${state}` : '';
    return makeRequest<any[]>(`/repos/${owner}/${repo}/issues/milestones${searchParams}`, {
      token: getAuthToken()!,
    });
  },

  createMilestone: (owner: string, repo: string, data: { title: string; description?: string; due_date?: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues/milestones`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  // Comments
  listComments: (owner: string, repo: string, number: number) =>
    makeRequest<any[]>(`/repos/${owner}/${repo}/issues/${number}/comments`, {
      token: getAuthToken()!,
    }),

  createComment: (owner: string, repo: string, number: number, data: { body: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/issues/${number}/comments`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),
};

// Groups API
export const groupsApi = {
  list: (owner: string, repo: string) =>
    makeRequest<{ groups: any[]; total: number }>(`/repos/${owner}/${repo}/groups`, {
      token: getAuthToken()!,
    }),

  getTree: (owner: string, repo: string) =>
    makeRequest<any[]>(`/repos/${owner}/${repo}/groups/tree`, {
      token: getAuthToken()!,
    }),

  get: (owner: string, repo: string, groupId: string) =>
    makeRequest<any>(`/repos/${owner}/${repo}/groups/${groupId}`, {
      token: getAuthToken()!,
    }),

  create: (owner: string, repo: string, data: {
    name: string;
    description?: string;
    kind?: string;
    color?: string;
    parent_id?: string;
    position?: number;
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/groups`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  update: (owner: string, repo: string, groupId: string, data: {
    name?: string;
    description?: string;
    kind?: string;
    color?: string;
    state?: string;
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/groups/${groupId}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  move: (owner: string, repo: string, groupId: string, data: { parent_id?: string; position: number }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/groups/${groupId}/move`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  delete: (owner: string, repo: string, groupId: string, cascade = false) =>
    makeRequest<void>(`/repos/${owner}/${repo}/groups/${groupId}?cascade=${cascade}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),

  getIssues: (owner: string, repo: string, groupId: string, includeDescendants = false) =>
    makeRequest<any[]>(`/repos/${owner}/${repo}/groups/${groupId}/issues?include_descendants=${includeDescendants}`, {
      token: getAuthToken()!,
    }),
};

// Releases API
export const releasesApi = {
  list: (owner: string, repo: string, state?: string) => {
    const searchParams = state ? `?state=${state}` : '';
    return makeRequest<{ releases: any[]; total: number }>(`/repos/${owner}/${repo}/releases${searchParams}`, {
      token: getAuthToken()!,
    });
  },

  get: (owner: string, repo: string, releaseId: string) =>
    makeRequest<any>(`/repos/${owner}/${repo}/releases/${releaseId}`, {
      token: getAuthToken()!,
    }),

  create: (owner: string, repo: string, data: { name: string; description?: string; target_date?: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/releases`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  update: (owner: string, repo: string, releaseId: string, data: {
    name?: string;
    description?: string;
    state?: string;
    target_date?: string;
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/releases/${releaseId}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  ship: (owner: string, repo: string, releaseId: string) =>
    makeRequest<any>(`/repos/${owner}/${repo}/releases/${releaseId}/ship`, {
      method: 'POST',
      token: getAuthToken()!,
    }),

  delete: (owner: string, repo: string, releaseId: string) =>
    makeRequest<void>(`/repos/${owner}/${repo}/releases/${releaseId}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),

  getIssues: (owner: string, repo: string, releaseId: string, state?: string) => {
    const searchParams = state ? `?state=${state}` : '';
    return makeRequest<any[]>(`/repos/${owner}/${repo}/releases/${releaseId}/issues${searchParams}`, {
      token: getAuthToken()!,
    });
  },
};

// Projects API
export const projectsApi = {
  list: (owner: string, repo: string) =>
    makeRequest<{ projects: any[]; total: number }>(`/repos/${owner}/${repo}/projects`, {
      token: getAuthToken()!,
    }),

  get: (owner: string, repo: string, projectId: string) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/${projectId}`, {
      token: getAuthToken()!,
    }),

  create: (owner: string, repo: string, data: { name: string; description?: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  update: (owner: string, repo: string, projectId: string, data: {
    name?: string;
    description?: string;
    state?: string;
  }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/${projectId}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  delete: (owner: string, repo: string, projectId: string) =>
    makeRequest<void>(`/repos/${owner}/${repo}/projects/${projectId}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),

  // Columns
  createColumn: (owner: string, repo: string, projectId: string, data: { name: string; position?: number }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/${projectId}/columns`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  updateColumn: (owner: string, repo: string, columnId: string, data: { name?: string; position?: number }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/columns/${columnId}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  deleteColumn: (owner: string, repo: string, columnId: string) =>
    makeRequest<void>(`/repos/${owner}/${repo}/projects/columns/${columnId}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),

  // Cards
  createCard: (owner: string, repo: string, columnId: string, data: { issue_id?: string; note?: string; position?: number }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/columns/${columnId}/cards`, {
      method: 'POST',
      body: data,
      token: getAuthToken()!,
    }),

  updateCard: (owner: string, repo: string, cardId: string, data: { note?: string; position?: number; issue_id?: string }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/cards/${cardId}`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  moveCard: (owner: string, repo: string, cardId: string, data: { column_id: string; position: number }) =>
    makeRequest<any>(`/repos/${owner}/${repo}/projects/cards/${cardId}/move`, {
      method: 'PATCH',
      body: data,
      token: getAuthToken()!,
    }),

  deleteCard: (owner: string, repo: string, cardId: string) =>
    makeRequest<void>(`/repos/${owner}/${repo}/projects/cards/${cardId}`, {
      method: 'DELETE',
      token: getAuthToken()!,
    }),
};

// Reviews API (cross-repo reviewer inbox)
export interface ReviewInboxItem {
  id: string;
  document_id: string;
  document_title: string;
  owner: string;
  repo: string;
  requested_by: string | null;
  requested_at: string;
  status: 'pending' | 'approved' | 'changes_requested';
  doc_review_status: string | null;
  revision_number: number | null;
  open_comments: number;
}

export interface ReviewInboxResponse {
  reviews: ReviewInboxItem[];
  total: number;
  pending: number;
}

export const reviewsApi = {
  listMine: (status?: 'pending' | 'approved' | 'changes_requested') => {
    const qs = status ? `?status=${status}` : '';
    return makeRequest<ReviewInboxResponse>(`/reviews${qs}`, {
      token: getAuthToken()!,
    });
  },
};

export { ApiError };