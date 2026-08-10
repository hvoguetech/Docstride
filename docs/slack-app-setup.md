# Slack App Setup (one-time, operator)

This platform integrates with Slack through a **single Slack app** that you register
once. After that, each workspace owner clicks **Add to Slack** in Settings → authorizes it
on *their* Slack workspace → done. We store a per-workspace bot token; no shared bot lives
in every customer's Slack.

The app powers two independent surfaces (a workspace can use either or both):

| Surface | Direction | What it needs |
|---------|-----------|---------------|
| **@mention DMs** — when someone `@mentions` a teammate in a comment/spec, that person gets a Slack DM with a deep link | **Outbound only** (`chat.postMessage`, `users.lookupByEmail`) | Bot scopes + install. **No Events API.** |
| **Support intake** — messages in mapped channels become support tickets | **Inbound** (Events API) | Bot scopes + install + an **Event Subscriptions request URL**. |

> If you only care about @mention notifications, you can skip Event Subscriptions entirely.

You only do this once. Workspace owners never see any of it — they just click **Add to Slack**.

> **This deployment (Revora, production):**
> | Thing | Value |
> |-------|-------|
> | API origin | `https://api.revora.dev` |
> | Frontend origin (`FRONTEND_BASE_URL`) | `https://revora.dev` |
> | OAuth redirect URL | `https://api.revora.dev/api/v1/slack/oauth/callback` |
> | Events request URL (optional; support intake) | `https://api.revora.dev/api/v1/connectors/slack/events` |
> | Railway project / service | `delightful-flow` / `api` (env `production`) |

---

## 0. Prerequisite — serve the API at `api.revora.dev`

The frontend currently calls the API at the raw Railway domain (`NEXT_PUBLIC_API_URL`), so
`api.revora.dev` must be added as a **custom domain on the `api` service** before Slack can
redirect there. Railway dashboard → project `delightful-flow` → **api** → **Settings →
Networking → Custom Domain** → `api.revora.dev` (or `railway domain api.revora.dev --service
api` after `railway login`). Then at your DNS registrar add the **CNAME** Railway shows:
`api` → `<target>.up.railway.app`. Wait for verified + TLS before continuing. (The frontend
can keep using the Railway domain — this only needs to route to the same `api` service.)

---

## 1. Create the app (fastest: from manifest)

Slack → **api.slack.com/apps → Create New App → From an app manifest** → pick a workspace →
paste the manifest below (already filled in for `api.revora.dev`).

```yaml
display_information:
  name: Revora
  description: Spec & decision @mention notifications, plus support intake.
  background_color: "#1f2937"
features:
  bot_user:
    display_name: revora
    always_online: true
oauth_config:
  redirect_urls:
    # Bot-install OAuth callback (must match SLACK_OAUTH_REDIRECT_URI in env)
    - https://api.revora.dev/api/v1/slack/oauth/callback
  scopes:
    bot:
      - chat:write            # post the DM (and support acks)
      - im:write              # open a DM channel to the mentioned user
      - users:read            # basic profile lookup
      - users:read.email      # users.lookupByEmail → resolve Slack id from email  ← REQUIRED for @mention DMs
      - team:read             # team/workspace info
      - channels:read         # list public channels (support channel picker)
      - channels:history      # read public-channel messages (support intake)
      - groups:read           # list private channels
      - groups:history        # read private-channel messages (support intake)
settings:
  # OPTIONAL — only needed for the support-intake surface. Omit this whole block for
  # @mention-DMs-only. Slack will POST a url_verification challenge here on save; the
  # endpoint echoes it automatically.
  event_subscriptions:
    request_url: https://api.revora.dev/api/v1/connectors/slack/events
    bot_events:
      - message.channels
      - message.groups
  org_deploy_enabled: false
  socket_mode_enabled: false
  token_rotation_enabled: false
```

> **Manual alternative:** Create app → **OAuth & Permissions** → add the bot scopes above and
> the redirect URL; **(optional) Event Subscriptions** → enable → set the request URL → add
> `message.channels` + `message.groups`. Same result.

After creation, on **Basic Information** grab: **Client ID**, **Client Secret**, and
**Signing Secret**.

---

## 2. Wire the credentials

You have two options — pick one:

### A. Platform-wide (recommended) — set once in the API env

The app is offered to every workspace automatically.

```
SLACK_CLIENT_ID=<Client ID>
SLACK_CLIENT_SECRET=<Client Secret>
SLACK_SIGNING_SECRET=<Signing Secret>          # only needed for support intake (verifies inbound events)
SLACK_OAUTH_REDIRECT_URI=https://api.revora.dev/api/v1/slack/oauth/callback
# MENTION_SLACK_NOTIFY=true                     # default true; set false to disable @mention DMs globally
# SLACK_OAUTH_SCOPES=...                        # defaults already include users:read.email — leave unset
```

The redirect URI **must exactly match** the redirect URL in the app config.

### B. Per-workspace — a customer brings their own Slack app

The workspace owner pastes their app's Client ID / Client Secret / Signing Secret in
Settings (stored encrypted; `PUT /api/v1/workspaces/{slug}/slack-app/credentials`). Per-workspace
creds override the platform env. Same scopes/redirect requirements apply.

---

## 3. Each workspace: Add to Slack

Workspace **Settings → Slack** shows an **Add to Slack** button once credentials resolve
(`GET /api/v1/workspaces/{slug}/slack-app` → `configured: true`). The owner clicks it →
authorizes on their Slack → Slack redirects back to `/settings?slack_connected=<slug>` and we
store the encrypted per-workspace bot token (`WorkspaceSlackInstall`).

That's it — `@mention` a teammate whose Slack account uses the same email as their platform
account and they'll get a DM.

---

## How @mention delivery resolves (and fails open)

On comment/spec save, `mentions.sync_mentions_safe` always writes the in-app inbox mention,
then fires a best-effort Slack DM off the request path. `notify_mention_slack`:

1. workspace → `slack_install.bot_token_for_workspace` — **no install → skip**
2. mentioned user's **email** → `slack_api.lookup_user_by_email` (needs `users:read.email`) —
   **not on this Slack / no email → skip**
3. `chat.postMessage(user_id, "*@author* <title>\n<deep-link>")`

Every miss is silent; the **in-app inbox mention always stands**. So Slack is purely additive.

### Troubleshooting
- **No DMs at all, but inbox works** → the workspace hasn't installed the app, or
  `MENTION_SLACK_NOTIFY=false`.
- **`missing_scope` in logs on `users.lookupByEmail`** → the install predates the
  `users:read.email` scope. **Re-install** ("Add to Slack" again) to grant it. Scope changes
  never apply to existing tokens.
- **DM to some people but not others** → those people aren't in that Slack workspace, or their
  Slack email differs from their platform email (lookup is by email).
- **`not_configured` on the status endpoint** → Client ID/Secret aren't set (env or per-workspace).

---

## Endpoint reference

| Purpose | Method / path |
|---------|---------------|
| Install status + "Add to Slack" URL | `GET /api/v1/workspaces/{slug}/slack-app` |
| Set per-workspace credentials | `PUT /api/v1/workspaces/{slug}/slack-app/credentials` |
| List bot-visible channels (support picker) | `GET /api/v1/workspaces/{slug}/slack-app/channels` |
| Uninstall (drop bot token) | `DELETE /api/v1/workspaces/{slug}/slack-app` |
| OAuth callback (Slack → us; redirect URL) | `GET /api/v1/slack/oauth/callback` |
| Inbound events (support intake; Events API request URL) | `POST /api/v1/connectors/slack/events` |
