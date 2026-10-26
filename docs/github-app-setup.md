# GitHub App Setup (one-time, operator)

This platform integrates with GitHub through a **single GitHub App** that you register
once. After this, every workspace just clicks **Install GitHub App** in Settings → it's
sent to GitHub (already logged in) → picks repositories → done. No personal access
tokens, no per-workspace credentials.

The App is **owned by your account/org** but installed **per customer**: each workspace
installs it on *their* GitHub org and grants *their* repos. You hold the one private key;
each installation is isolated and scoped to the repos that installer selected.

> You only do this once. Workspace owners never see any of it.

---

## 1. Register the App

GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**
(register it under an **organization** you control if you don't want it tied to a personal account).

| Field | Value |
|-------|-------|
| **GitHub App name** | e.g. `Acme Project Manager` (becomes the slug `acme-project-manager`) |
| **Homepage URL** | your app's URL |
| **Callback URL** | `https://<your-api-host>/api/v1/github/setup/callback` |
| **Webhook URL** | `https://<your-api-host>/api/v1/github/webhooks` |
| **Webhook secret** | generate a strong random string — you'll reuse it in env |
| **Where can this App be installed?** | **Any account** ← makes it multi-tenant (customers can install it) |

### Permissions (Repository)
- **Contents** → Read & write (write is used by the document GitHub mirror — Settings › Document lifecycle — and by Builder `/promote`; read-only is enough if you use neither)
- **Pull requests** → Read & write
- **Metadata** → Read-only (auto-selected)

### Subscribe to events
- **Pull request** (drives linked-PR state auto-sync + auto-linking a PR to any issue its
  title/body references via `#N`)
- **Push** (drives commit auto-linking: each pushed commit whose message references `#N` is
  linked to issue N — link-only, it never closes the issue)

Create the App. GitHub then shows the **App ID** and a button to **Generate a private key**
(downloads a `.pem`). Also note the **Client ID** and generate a **Client secret**.

---

## 2. Set the env vars (once)

On the API service:

```bash
GITHUB_APP_ID=123456
GITHUB_APP_SLUG=acme-project-manager        # github.com/apps/<slug> — drives the install URL
GITHUB_APP_CLIENT_ID=Iv1.xxxxxxxx
GITHUB_APP_CLIENT_SECRET=xxxxxxxx
GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"
GITHUB_APP_WEBHOOK_SECRET=<the webhook secret from step 1>
# Optional — defaults to the callback derived from the request host:
GITHUB_SETUP_REDIRECT_URI=https://<your-api-host>/api/v1/github/setup/callback
```

Notes:
- The private key PEM may be stored with literal `\n` (the backend unescapes it) or as a
  real multiline value.
- All secrets are read straight from env; per-workspace overrides (Settings → Advanced)
  are encrypted at rest with Fernet.

Run the DB migration so the install tables exist:

```bash
cd apps/api && alembic upgrade head
```

---

## 2b. (Optional) OAuth App — the "Connect with GitHub" alternative

If you also want the simpler, Gmail-style **Connect with GitHub** button (user-scoped,
no private key), register an **OAuth App** (GitHub → Developer settings → **OAuth Apps**
→ New OAuth App):

| Field | Value |
|-------|-------|
| **Authorization callback URL** | `https://<your-api-host>/api/v1/github/oauth/callback` |

Then set:

```bash
GITHUB_OAUTH_CLIENT_ID=...
GITHUB_OAUTH_CLIENT_SECRET=...
GITHUB_OAUTH_REDIRECT_URI=https://<your-api-host>/api/v1/github/oauth/callback   # optional
GITHUB_OAUTH_SCOPES=repo,read:user                                              # default
```

Differences vs the GitHub App:
- **User-scoped token** — acts as the connecting user and sees *their* repos (`/user/repos`),
  not an org installation with per-repo selection.
- **No PR webhook auto-sync** — that stays App-only. OAuth users link PRs/commits manually
  (or via the MCP tools), which still works.
- Token resolution **prefers an App installation** when both exist for a workspace.

If both are configured, Settings shows **Install GitHub App** (recommended) *and*
**Connect with GitHub**.

## 3. What users do (zero setup)

1. Workspace owner opens **Settings → GitHub App** → clicks **Install GitHub App**.
2. GitHub opens (they're already logged in) → they choose their org and which repos to grant.
3. GitHub redirects back; the workspace is now connected.
4. They click **Link Repos** to attach a GitHub repo to a project, then attach PRs/branches
   from any issue.

---

## How it works (reference)

- The backend signs a short-lived app JWT (RS256) with the private key, exchanges it for a
  ~1-hour **installation token** per workspace, and uses that to list repos/PRs and read
  branches server-side. Tokens are cached until just before expiry.
- The `pull_request` webhook is verified against `GITHUB_APP_WEBHOOK_SECRET`
  (`X-Hub-Signature-256`, HMAC-SHA256) and refreshes the state of PRs already linked to an
  issue. It never auto-creates links.
- Per-workspace credentials (Settings → *Advanced: use your own GitHub App*) override the
  env values for white-label customers; blank fields fall back to the platform App above.

Code: `apps/api/app/api/github.py`, `apps/api/app/services/github_install.py`,
`apps/api/app/services/connectors/github_api.py`.
