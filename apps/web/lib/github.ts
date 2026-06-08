/**
 * GitHub integration utilities.
 * Reads saved token and repo references from localStorage.
 * Calls GitHub API directly from the browser.
 */

export interface GitHubRepoRef {
  id: number;
  full_name: string;
  name: string;
  description: string | null;
  private: boolean;
  html_url: string;
  default_branch: string;
  language: string | null;
}

export interface GitHubPR {
  number: number;
  title: string;
  state: string;  // open, closed
  html_url: string;
  user: { login: string; avatar_url: string };
  head: { ref: string };  // branch name
  base: { ref: string };
  created_at: string;
  merged_at: string | null;
  draft: boolean;
}

export interface GitHubBranch {
  name: string;
  commit: { sha: string };
  protected: boolean;
}

function getToken(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('githubToken');
}

export function isGitHubConnected(): boolean {
  return !!getToken();
}

export function getGitHubUsername(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('githubUsername');
}

export function getSavedRepos(): GitHubRepoRef[] {
  if (typeof window === 'undefined') return [];
  return JSON.parse(localStorage.getItem('githubRepos') || '[]');
}

async function ghFetch<T>(path: string): Promise<T> {
  const token = getToken();
  if (!token) throw new Error('GitHub not connected');

  const res = await fetch(`https://api.github.com${path}`, {
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/vnd.github.v3+json',
    },
  });

  if (!res.ok) {
    throw new Error(`GitHub API error: ${res.status}`);
  }

  return res.json();
}

/** List PRs for a repo */
export async function listPRs(owner: string, repo: string, state: 'open' | 'closed' | 'all' = 'open'): Promise<GitHubPR[]> {
  return ghFetch<GitHubPR[]>(`/repos/${owner}/${repo}/pulls?state=${state}&per_page=30&sort=updated`);
}

/** List branches for a repo */
export async function listBranches(owner: string, repo: string): Promise<GitHubBranch[]> {
  return ghFetch<GitHubBranch[]>(`/repos/${owner}/${repo}/branches?per_page=50`);
}

/** Search PRs by title */
export async function searchPRs(owner: string, repo: string, query: string): Promise<GitHubPR[]> {
  const prs = await listPRs(owner, repo, 'all');
  if (!query) return prs;
  const q = query.toLowerCase();
  return prs.filter(pr => pr.title.toLowerCase().includes(q) || String(pr.number).includes(q));
}