// The platform's repo-scoped, read-only skills API — the same endpoints the MCP/agents use:
//   GET /api/v1/repos/{owner}/{repo}/skills        -> [{ slug, name, description, ... }]
//   GET /api/v1/repos/{owner}/{repo}/skills/{slug}  -> { ..., body }
// Reads are open to anyone with repo access; we authenticate with an agent key (gpc_…).

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function headers(key) {
  const h = { Accept: 'application/json' };
  if (key) h['X-API-Key'] = key;
  return h;
}

async function request(apiBase, path, key) {
  const url = `${apiBase.replace(/\/$/, '')}/api/v1${path}`;
  let res;
  try {
    res = await fetch(url, { headers: headers(key) });
  } catch (e) {
    throw new ApiError(0, `Could not reach ${url} — ${e?.message || e}`);
  }
  if (res.status === 401 || res.status === 403) {
    throw new ApiError(res.status, `Not authorized (HTTP ${res.status}). Pass a valid agent key via --key or $ROS_API_KEY.`);
  }
  if (res.status === 404) {
    throw new ApiError(404, `Not found (HTTP 404): ${path}. Check the owner/repo.`);
  }
  if (!res.ok) {
    let detail = '';
    try { detail = (await res.json())?.detail || ''; } catch { /* ignore */ }
    throw new ApiError(res.status, `HTTP ${res.status} for ${path}${detail ? ` — ${detail}` : ''}`);
  }
  return res.json();
}

/** Summaries (no body) for every active skill available to the repo. */
export function listSkills(apiBase, owner, repo, key) {
  return request(apiBase, `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/skills`, key);
}

/** Full skill including its markdown `body`. */
export function getSkill(apiBase, owner, repo, slug, key) {
  return request(
    apiBase,
    `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/skills/${encodeURIComponent(slug)}`,
    key,
  );
}
