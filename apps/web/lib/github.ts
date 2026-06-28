/**
 * GitHub integration utilities (tokenless GitHub App).
 *
 * All GitHub access now goes through OUR backend, which holds a per-workspace GitHub
 * App installation and mints short-lived installation tokens server-side. The browser
 * never sees a token. These helpers call the repo-scoped read endpoints
 * (/repos/{owner}/{repo}/github/...) using the internal owner/repo from the URL — the
 * backend resolves the linked GitHub repo and the workspace's installation.
 */

import { apiFetch } from '@/lib/use-api';

export interface GitHubPR {
  number: number;
  title: string;
  state: string;            // open | closed | merged
  html_url: string | null;
  author: string | null;
  branch: string | null;    // head ref
  base: string | null;
  draft: boolean;
  merged_at: string | null;
  created_at: string | null;
}

export interface GitHubBranch {
  name: string;
  sha: string | null;
  protected: boolean;
}

export interface GitHubRepoLinkStatus {
  connected: boolean;       // the repo's workspace has the App installed
  linked: boolean;          // this repo has a github_owner/repo link
  github_owner: string | null;
  github_repo: string | null;
  github_default_branch: string | null;
}

/** Repo-scoped GitHub status: is the App installed for this repo's workspace + is it linked. */
export async function getRepoGitHubStatus(owner: string, repo: string): Promise<GitHubRepoLinkStatus> {
  return apiFetch<GitHubRepoLinkStatus>(`/repos/${owner}/${repo}/github/status`);
}

/** List PRs for the GitHub repo this repository is linked to (server-side, tokenless). */
export async function listPRs(owner: string, repo: string,
                              state: 'open' | 'closed' | 'all' = 'open'): Promise<GitHubPR[]> {
  return apiFetch<GitHubPR[]>(`/repos/${owner}/${repo}/github/pulls?state=${state}`);
}

/** List branches for the linked GitHub repo (server-side, tokenless). */
export async function listBranches(owner: string, repo: string): Promise<GitHubBranch[]> {
  return apiFetch<GitHubBranch[]>(`/repos/${owner}/${repo}/github/branches`);
}

/** Client-side title/number filter over a fetched PR list. */
export function filterPRs(prs: GitHubPR[], query: string): GitHubPR[] {
  if (!query) return prs;
  const q = query.toLowerCase();
  return prs.filter((pr) => pr.title.toLowerCase().includes(q) || String(pr.number).includes(q));
}
