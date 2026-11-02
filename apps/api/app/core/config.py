"""Application configuration settings."""

import secrets
from pathlib import Path
from typing import Any, List, Optional, Union
from pydantic import AnyHttpUrl, validator
from pydantic_settings import BaseSettings

# Resolve .env files by absolute path so they load no matter the process CWD
# (uvicorn from apps/api, a worker, a cron, or a test from repo root). The
# monorepo-root .env is read first; a local apps/api/.env overrides it.
# In the Docker image the code lives at /app/app/core/config.py — far shallower
# than the dev tree — so parents[4] would IndexError. Guard the depth and fall
# back to the app dir (there's no .env in the container anyway; env comes from
# the platform), so import never crashes at boot.
_parents = Path(__file__).resolve().parents
_API_DIR = _parents[2] if len(_parents) > 2 else _parents[-1]       # apps/api (dev) / /app (docker)
_REPO_ROOT = _parents[4] if len(_parents) > 4 else _API_DIR         # monorepo root (dev); app dir (docker)
_ENV_FILES = (str(_REPO_ROOT / ".env"), str(_API_DIR / ".env"))


class Settings(BaseSettings):
    """Application settings from environment variables."""

    # API settings
    API_V1_STR: str = "/api/v1"
    PROJECT_NAME: str = "Ramanaos"
    VERSION: str = "1.0.0"
    DESCRIPTION: str = "Ramanaos project management system"

    # CORS
    BACKEND_CORS_ORIGINS: List[AnyHttpUrl] = ["http://localhost:3000"]

    @validator("BACKEND_CORS_ORIGINS", pre=True)
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> Union[List[str], str]:
        if isinstance(v, str) and not v.startswith("["):
            return [i.strip() for i in v.split(",")]
        elif isinstance(v, (list, str)):
            return v
        raise ValueError(v)

    # Security
    SECRET_KEY: str = secrets.token_urlsafe(32)
    JWT_SECRET: str = secrets.token_urlsafe(32)
    JWT_REFRESH_SECRET: str = secrets.token_urlsafe(32)
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8  # 8 days
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 30  # 30 days

    # Google OAuth (Sign in with Google) + multi-tenancy.
    # One tenant = one workspace, keyed by the Google Workspace hosted-domain (hd).
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_OAUTH_REDIRECT_URI: Optional[str] = None   # e.g. https://<api>/api/v1/auth/google/callback
    FRONTEND_BASE_URL: str = "http://localhost:3000"  # where the callback returns the user with a token
    # Consumer providers (no business hd) are rejected; allow-list extra domains if needed.
    # DM the @mentioned person on Slack when a comment/mention names them (best-effort; needs the
    # workspace's Slack install + a matching email). Off-switch for the whole behavior.
    MENTION_SLACK_NOTIFY: bool = True

    # Outbound email (invitations #275, best-effort) via SMTP — provider-agnostic (SES / Postmark /
    # Resend / Mailgun / Gmail all speak SMTP). Configure in Railway. Unset SMTP_HOST or EMAIL_FROM →
    # email is skipped and features fall back (invites still work via the copyable /invite link).
    SMTP_HOST: Optional[str] = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_STARTTLS: bool = True                  # STARTTLS on 587/25; port 465 uses implicit SSL
    EMAIL_FROM: Optional[str] = None            # e.g. no-reply@revora.dev (domain must be verified)
    EMAIL_FROM_NAME: str = "Revora"

    # Scoped-agent-key ros-tool enforcement (enforcement increment 1). Applies ONLY to bound
    # agent keys (agent-user with agent_definition_key + agent_workspace_id set); legacy/unbound
    # keys and humans are never affected. Modes:
    #   "warn"    — allow, but log+count every call a bound agent's allow-list would block (shadow).
    #   "enforce" — 403 a bound agent's write to a tool outside its allow-list / another tenant.
    #   "off"     — no checks at all.
    # Default "enforce": scoped keys are confined to their agent's allow-list. Safe to default on —
    # it affects ONLY bound (minted) keys; legacy/unbound keys + humans are untouched. Set the env
    # var to "warn" (log-only) if a real crew hits a gap in a role/BASELINE before you've tuned it.
    AGENT_TOOL_ENFORCEMENT: str = "enforce"

    # API-key limits (agent-readiness M3.3), shared across API instances via Redis (in-process
    # fallback). Per key: every request; per key + tool: governed WRITE tools only. 0 disables.
    AGENT_KEY_RATE_LIMIT_RPM: int = 600
    AGENT_TOOL_WRITE_RPM: int = 120
    # Retire unbound (legacy, full-workspace) agent keys (M3.4): until this ISO date they work with a
    # Deprecation header; after it they're refused. Unset = keep working (warning only).
    UNBOUND_AGENT_KEYS_CUTOFF: Optional[str] = None

    # Kill-switch for command overrides: when a capability (e.g. /refine) is bound to an external
    # command, run the external workflow instead of the in-app prompt flow. Default on — it affects
    # ONLY workspaces that have created a binding. Set False to ignore all bindings and force the
    # built-in flow. (docs/command-overrides-increment-1.md)
    COMMAND_OVERRIDES_ENABLED: bool = True

    # Database
    DATABASE_URL: str = "postgresql://postgres:postgres@localhost:5432/gh_projects_clone"

    # File Storage
    STORAGE_DRIVER: str = "local"  # "local" | "s3" | "minio" (s3/minio are equivalent)
    MINIO_ENDPOINT: str = "localhost:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin123"
    MINIO_BUCKET_NAME: str = "gh-projects-files"
    MINIO_USE_SSL: bool = False
    LOCAL_STORAGE_PATH: str = "/tmp/gh-projects-uploads"

    # S3 / S3-compatible object storage (AWS S3, MinIO, Cloudflare R2, Backblaze, …).
    # Used when STORAGE_DRIVER in {"s3", "minio"}. Each value falls back to the legacy
    # MINIO_* setting (resolved in object_store) so existing setups keep working.
    S3_ENDPOINT_URL: Optional[str] = None      # None = AWS S3; set host[:port] for MinIO/R2/etc.
    S3_REGION: str = "us-east-1"
    S3_ACCESS_KEY_ID: Optional[str] = None
    S3_SECRET_ACCESS_KEY: Optional[str] = None
    S3_BUCKET: Optional[str] = None
    S3_USE_SSL: Optional[bool] = None
    S3_PUBLIC_BASE_URL: Optional[str] = None   # optional CDN/public host for shareable links
    S3_USE_IAM_ROLE: bool = False              # AWS: authenticate via the task/instance IAM role, not keys
    S3_PRESIGN_UPLOAD_TTL: int = 3600          # presigned PUT lifetime (seconds)
    S3_PRESIGN_DOWNLOAD_TTL: int = 300         # presigned GET lifetime (seconds)

    # Rate Limiting
    RATE_LIMIT_PER_MINUTE: int = 60
    RATE_LIMIT_PER_MINUTE_AUTHENTICATED: int = 1000

    # LLM / spec-extraction agent (c6g.7 / PRD→test_case_spec, plan §9).
    # Extraction no-ops when ANTHROPIC_API_KEY is unset, so the platform runs fine
    # without it; set the key to activate the server-side extraction agent.
    ANTHROPIC_API_KEY: Optional[str] = None
    SPEC_EXTRACTION_MODEL: str = "claude-opus-4-8"  # plan default; sonnet for cost at scale
    SPEC_EXTRACTION_ENABLED: bool = True            # master switch (independent of key presence)
    # Staged spec-generation pipeline (atlas #425). OFF → SpecWriterEngine.execute() runs its inline
    # legacy body. ON → it delegates to the data-driven spec_pipeline (same stages, reorderable per
    # workflow). Behavior-identical when on with the default pipeline; a no-op kill switch when off.
    SPEC_PIPELINE_ENABLED: bool = False
    # Pre-draft "ask-first" gate (atlas #401): before a full draft, judge whether the idea + retrieved
    # context is enough; if not, surface blocking clarifying questions + a skeleton instead of guessing.
    SPEC_ASK_FIRST_ENABLED: bool = True
    # Per-stage AI config rollout (epic #356). While True, an UNCONFIGURED stage
    # (no owner/admin key) falls back to the platform env key so nothing goes dark before
    # per-stage configs are seeded. Flip to False to enforce the cost policy (unconfigured =
    # off). Hard-disabled stages are OFF regardless of this flag.
    AI_STAGE_PLATFORM_FALLBACK: bool = True
    # Reflection memory (atlas #259): on a task-bearing run's close, spawn a `reflect` run that
    # distills reusable lessons from its trace. Opt-in — it spends tokens + spawns a run per task.
    REFLECTION_ENABLED: bool = False
    # Engineering Memory (atlas #519/#520): during the same `reflect` run, also distill a
    # structured Engineering Memory Record (Task/Root Cause/Files/Decision/Tradeoffs/Tests/
    # Components) → a governed Document(context_type=decision), on top of the atomic lessons.
    # Opt-in on top of REFLECTION_ENABLED; when off the reflect run writes lessons only (legacy).
    ENGINEERING_MEMORY_ENABLED: bool = False
    # LangGraph runtime (atlas #259 M5): use the Postgres checkpointer so a paused (waiting) graph
    # resumes on any worker. Off = in-process MemorySaver (correct only within one process).
    LANGGRAPH_POSTGRES_CHECKPOINTER: bool = False
    # E2B orchestrator bridge (atlas #259 M5): dispatch `claude -p` runs + capture their decisions.
    # ORCHESTRATOR_URL empty → dispatch is disabled (no-op). *_SECRET are the shared secrets:
    # INTERNAL for API→orchestrator (its INTERNAL_API_SECRET); INGEST for orchestrator→API posts.
    ORCHESTRATOR_URL: Optional[str] = None
    ORCHESTRATOR_INTERNAL_SECRET: Optional[str] = None
    ORCHESTRATOR_INGEST_SECRET: Optional[str] = None
    # Interactive full-stack preview route (atlas #259): Neon branch-per-spec (durable data) + the
    # standalone `freestyle-svc` (its SDK is Node) which the API reaches over the private network.
    # FREESTYLE_API_KEY lives on freestyle-svc, never here or in a VM. Freestyle is DECOUPLED from
    # the E2B orchestrator — the preview route needs only FREESTYLE_SERVICE_URL (+ its shared secret)
    # and Neon, not ORCHESTRATOR_URL. Unset → the preview route is disabled and only E2B is active.
    FREESTYLE_SERVICE_URL: Optional[str] = None
    FREESTYLE_SERVICE_SECRET: Optional[str] = None
    # Real-time collaborative PRD editing (atlas #602, epic #597 Phase 1). The browser opens a
    # websocket to the standalone Hocuspocus (Node) service using a short-lived collab JWT the API
    # mints (signed with JWT_SECRET; the Hocuspocus server verifies HS256 with the same secret).
    # COLLAB_EDIT_ENABLED off → the collab-token endpoint 403s and the editor stays single-writer
    # (async mode). HOCUSPOCUS_URL (wss://…) is handed to the browser in the token response.
    COLLAB_EDIT_ENABLED: bool = False
    HOCUSPOCUS_URL: Optional[str] = None
    # Semantica graph-native context/decision substrate (atlas #620, epic #607 / #618). Atlas-MEDIATED
    # ingest: Atlas extracts each workspace's artifact spine (read-only, its own DB) and PUSHES the
    # node/edge lists to the standalone Semantica service — Atlas's DB never leaves its boundary.
    # Multi-tenant: one namespace/graph per workspace_id. OFF unless SEMANTICA_INGEST_ENABLED + URL set
    # (then reindex is a no-op dry-run returning counts). SEMANTICA_API_KEY is sent as X-API-Key.
    SEMANTICA_INGEST_ENABLED: bool = False       # master switch for pushing the graph
    # Target = the Atlas-owned graph-svc (atlas #626): reproducible, X-Internal-Token auth. Falls back
    # to the legacy Semantica service (SEMANTICA_URL + X-API-Key) if GRAPH_SVC_URL is unset.
    GRAPH_SVC_URL: Optional[str] = None
    GRAPH_SVC_TOKEN: Optional[str] = None
    SEMANTICA_URL: Optional[str] = None
    SEMANTICA_API_KEY: Optional[str] = None
    # Semantica KG service (slim cloud build) — the richer glossary/KG layer (typed entity/relation
    # extraction, ontology, provenance) that runs ALONGSIDE the native graph-svc glossary. Additive +
    # opt-in: the rich-KG endpoints 503 when SEMANTICA_SVC_URL is unset. Token sent as X-API-Key.
    SEMANTICA_SVC_URL: Optional[str] = None
    SEMANTICA_SVC_TOKEN: Optional[str] = None
    # Document parsing (atlas #648): the Docling parse-svc. When set, doc_import routes PDF/Word here for
    # high-fidelity markdown; it FALLS BACK to the in-process pypdf/python-docx parser on any failure, so
    # this is a fidelity upgrade, never a hard dependency. PARSE_SVC_TOKEN is sent as X-Internal-Token.
    PARSE_SVC_URL: Optional[str] = None
    PARSE_SVC_TOKEN: Optional[str] = None
    # Max size of a document upload ingested into a Document (atlas #649). Larger uploads are rejected
    # (413) before we store/parse them. 5 MB default.
    DOC_UPLOAD_MAX_BYTES: int = 5 * 1024 * 1024
    # Event-driven refresh (atlas #622): on doc/issue/decision changes, enqueue an async, debounced
    # per-workspace reindex so the graph stays fresh. OFF by default — flip on only after Semantica
    # ops-scaling (single-worker blocks on sync LLM). Structural-only on events; terms via the periodic worker.
    # External-tracker 2-way sync (atlas #412). OFF by default — flip on per environment once a
    # workspace has connected Linear + configured a ProjectSyncMapping. When on, issue mutations
    # enqueue an async push (push_issue fast-skips repos with no mapping, so blanket enqueue is cheap).
    TRACKER_SYNC_ENABLED: bool = False
    # Platform-level HMAC secret Linear signs inbound webhooks with (Linear-Signature header).
    LINEAR_WEBHOOK_SECRET: Optional[str] = None
    SEMANTICA_AUTO_REINDEX_ENABLED: bool = False
    # Periodic full reindex (incl. LLM terms) of all workspaces — graph freshness backstop (#628).
    SEMANTICA_RECONCILE_INTERVAL_SECS: int = 21600  # 6h
    # Entity-grain incremental (atlas #631): on a change event, reindex only the changed entity's
    # subtree/neighborhood (doc→sections→ACs+terms | issue+its edges | decision) via graph-svc /upsert —
    # not the whole workspace. Falls back to a full-workspace reindex when the target has no /upsert
    # (legacy Semantica) or the event carries no entity id. The 6h reconcile stays the correctness backstop.
    SEMANTICA_INCREMENTAL_ENABLED: bool = True
    # Freshness SLO (atlas #631): a workspace whose graph hasn't refreshed within this window is STALE.
    # Default = 2× the reconcile interval (so a single missed reconcile is tolerated, two is a breach).
    SEMANTICA_FRESHNESS_SLO_SECS: int = 43200        # 12h
    SEMANTICA_FRESHNESS_CHECK_INTERVAL_SECS: int = 3600  # hourly staleness sweep + alert
    # Pooled dev Supabase for generated-app previews (atlas #591). A single Atlas-owned Supabase
    # project injected as VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY into EVERY greenfield preview
    # during iteration — so a scaffolded app can talk to a real backend without per-app provisioning.
    # The user's OWN project is provisioned only at Publish (#594). Shared across previews (no per-
    # preview isolation yet — that arrives with project-per-app at Publish). Anon key only, never
    # service_role. Unset → the preview boots with Supabase unconfigured (the starter degrades).
    PREVIEW_SUPABASE_URL: Optional[str] = None
    PREVIEW_SUPABASE_ANON_KEY: Optional[str] = None
    # Activepieces connector engine (atlas #503/#504). Base URL of the self-hosted CE instance we
    # consume connectors from. Unset → the Connections feature is disabled (endpoints return
    # "not configured"). The catalog (/api/v1/pieces) is public; per-workspace connections + OAuth
    # (P2/#505) will use an admin API key added later.
    ACTIVEPIECES_URL: Optional[str] = None
    # Service-account creds our backend signs in with to drive the CE connections API (atlas #505,
    # P2). CE has no platform API key (that's EE), so we auth as a normal ADMIN user (sign-in → JWT)
    # and create/list/delete connections in the single CE project, namespaced per workspace.
    ACTIVEPIECES_SVC_EMAIL: Optional[str] = None
    ACTIVEPIECES_SVC_PASSWORD: Optional[str] = None
    ACTIVEPIECES_PROJECT_ID: Optional[str] = None
    # Let agents USE a workspace's connectors at runtime (atlas #506, P3): inject the workspace's own
    # AP-project MCP (locked to ap_run_action + reads) into a connector-capable agent's tool sources.
    # OFF until a connector-capable agent runtime consumes it — the plumbing is inert while false.
    CONNECTOR_AGENTS_ENABLED: bool = False
    # Connector enablement (atlas #506): which connectors are ENABLED to connect + for agents to use.
    # Default posture is ALL official connectors — unset or "*". To narrow: "vetted" → the curated
    # built-in set; or a comma-separated key list (short piece names, e.g. "openai,slack,gmail"). The
    # full catalog stays browsable regardless; this only gates which can be connected/used.
    CONNECTOR_ALLOWLIST: Optional[str] = None
    # Public base URL of THIS api for the connector OAuth2 redirect (atlas #506). The callback is
    # ``{base}/api/v1/connector-oauth/callback`` — it must be registered verbatim in each provider's
    # OAuth app. Unset → derived from the incoming request (works, but pin it in prod for stability).
    CONNECTOR_OAUTH_REDIRECT_BASE: Optional[str] = None
    # Which pipeline execution substrate runs a pipeline (atlas #539). ``inline`` = today's
    # synchronous in-process executor (default — behaviour-preserving); ``langgraph`` = durable
    # LangGraph runtime (checkpointed, crash-recoverable); ``inngest`` = durable Inngest functions.
    # Flip per-env only after validating the target runtime on qa.
    PIPELINE_RUNTIME: str = "inline"
    # Inngest durable pipeline runtime (atlas #539 P1.5 — the B2 config option). INERT unless
    # INNGEST_ENABLED; only used when PIPELINE_RUNTIME=inngest. A launch/resume becomes an Inngest
    # EVENT and an Inngest function runs the (idempotent) executor inside a retried step — Inngest
    # adds durable delivery + retries + observability; our DB-cursor executor gives per-node
    # idempotency + resume-from-cursor. Self-hosted (set INNGEST_BASE_URL) or Inngest Cloud (leave it
    # empty + set the cloud keys). No secret defaults here — keys resolve from the env at run time.
    INNGEST_ENABLED: bool = False
    INNGEST_APP_ID: str = "atlas-pipelines"
    INNGEST_DEV: bool = False                     # True → dev mode (no request signing), local dev server
    INNGEST_EVENT_KEY: Optional[str] = None       # to SEND events (Cloud); dev server ignores it
    INNGEST_SIGNING_KEY: Optional[str] = None     # for the serve endpoint to verify Inngest requests
    INNGEST_BASE_URL: Optional[str] = None        # self-hosted Inngest (API + event API); None = Cloud
    INNGEST_SERVE_ORIGIN: Optional[str] = None    # our public origin Inngest calls back (https://api…)
    INNGEST_SERVE_PATH: Optional[str] = None       # serve path; None → the SDK default (/api/inngest)
    INNGEST_MAX_RETRIES: int = 3
    # Highlight-to-issue (atlas #540): select a span of a document → create an issue that references
    # the highlighted part (DocumentAnnotation + issue_documents.annotation_id). OFF by default —
    # gates the annotation CRUD + create-issue-from-selection endpoints and the doc-viewer highlight UI.
    DOC_ANNOTATIONS_ENABLED: bool = False
    # Attach-existing-repo builder mode (atlas #302). OFF by default — the whole connect/scan/provision
    # entry is gated here so it's unreachable until explicitly enabled (instant kill switch); nothing
    # in the spec workflow changes while it's off.
    BUILDER_ATTACH_REPO_ENABLED: bool = False
    NEON_API_KEY: Optional[str] = None
    NEON_API_URL: str = "https://console.neon.tech/api/v2"
    NEON_PROJECT_ID: Optional[str] = None        # parent project a per-spec branch is cut from
    # Advisory spec attribute scoring (docs/spec-attribute-scoring-plan.md). Shares the
    # extraction LLM boundary/key; this toggle turns scoring off independently. Advisory
    # only — scores never gate a transition.
    SPEC_SCORING_ENABLED: bool = True

    # Customer-support connectors (Slack / Gmail intake → support tickets).
    # Each is optional; a connector no-ops/401s without its config.
    SLACK_SIGNING_SECRET: Optional[str] = None   # verifies inbound Slack Events API requests
    SLACK_BOT_TOKEN: Optional[str] = None        # xoxb-… ; used to post acks back to the thread
    SLACK_SUPPORT_CHANNELS: Optional[str] = None  # comma-sep channel ids treated as support intake
    GMAIL_PUBSUB_AUDIENCE: Optional[str] = None  # expected aud for Pub/Sub push OIDC token (verify)
    # Rule-based intake classifier (until the LLM classifier is wired). Comma-sep keywords;
    # a message in a support channel, or matching a keyword, or using the trigger, is an issue.
    SUPPORT_ISSUE_KEYWORDS: str = "issue,bug,error,broken,not working,can't,cannot,failed,outage,help"
    SUPPORT_ISSUE_TRIGGER: str = "/issue"        # explicit opt-in trigger token

    # Slack app (single platform app: "Add to Slack"). A workspace owner installs OUR
    # bot into their Slack; we store the per-workspace bot token and read a per-client
    # channel. SLACK_SIGNING_SECRET (above) verifies the one app-level Events endpoint.
    SLACK_CLIENT_ID: Optional[str] = None
    SLACK_CLIENT_SECRET: Optional[str] = None
    SLACK_OAUTH_REDIRECT_URI: Optional[str] = None   # e.g. https://<api>/api/v1/slack/oauth/callback
    # Bot scopes requested at install. Covers BOTH Slack surfaces:
    #  • support intake  → channels/groups read+history (read messages, list channels)
    #  • @mention DMs     → chat:write + im:write (open & post a DM to the mentioned person),
    #                       users:read.email (resolve their Slack id from their email via
    #                       users.lookupByEmail — WITHOUT this scope the lookup 500s missing_scope
    #                       and no DM is ever sent), users:read + team:read (profile/team info).
    # NB: changing this only takes effect for installs done AFTER the change — existing workspaces
    # must RE-INSTALL ("Add to Slack" again) to grant the added scopes.
    SLACK_OAUTH_SCOPES: str = ("channels:read,channels:history,groups:read,groups:history,"
                               "chat:write,im:write,team:read,users:read,users:read.email")

    # GitHub App (tokenless integration). A workspace owner installs OUR (or their own,
    # per-workspace-configured) GitHub App via GitHub's install portal; we store the
    # per-workspace installation_id and mint short-lived installation tokens (RS256 JWT
    # signed with the App private key) to list repos/PRs server-side and verify webhooks.
    # Any field left blank falls back to these platform-env defaults. The private key is
    # the full PEM (use \n-escaped or a real multiline value in the env).
    GITHUB_APP_ID: Optional[str] = None
    GITHUB_APP_SLUG: Optional[str] = None              # github.com/apps/<slug> — drives the install URL
    GITHUB_APP_CLIENT_ID: Optional[str] = None
    GITHUB_APP_CLIENT_SECRET: Optional[str] = None
    GITHUB_APP_PRIVATE_KEY: Optional[str] = None       # PEM (RSA); \n-escaped allowed
    GITHUB_APP_WEBHOOK_SECRET: Optional[str] = None    # verifies X-Hub-Signature-256 on /github/webhooks
    GITHUB_SETUP_REDIRECT_URI: Optional[str] = None    # e.g. https://<api>/api/v1/github/setup/callback
    GITHUB_API_BASE: str = "https://api.github.com"

    # GitHub OAuth App (the Gmail-style "Connect with GitHub" alternative to the App).
    # Only a client id + secret — no private key. The connecting user authorizes; we store
    # a per-workspace user-scoped token and list/read the user's repos. Token resolution
    # prefers an App installation when present, else falls back to this OAuth token.
    GITHUB_OAUTH_CLIENT_ID: Optional[str] = None
    GITHUB_OAUTH_CLIENT_SECRET: Optional[str] = None
    GITHUB_OAUTH_REDIRECT_URI: Optional[str] = None    # e.g. https://<api>/api/v1/github/oauth/callback
    GITHUB_OAUTH_SCOPES: str = "repo,read:user"        # repo read/write + identify the user

    # Async task queue (Celery + Redis). Railway provides Redis; tests run eager.
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: Optional[str] = None      # falls back to REDIS_URL
    CELERY_RESULT_BACKEND: Optional[str] = None  # falls back to REDIS_URL
    CELERY_TASK_ALWAYS_EAGER: bool = False       # True in tests → tasks run in-process

    # Live run/fleet SSE fan-out. "memory" = in-process broker (single worker; default,
    # dev/test). "redis" = Redis pub/sub fan-out so SSE works across multiple API
    # replicas (set in prod when running >1 worker/instance). See services/run_stream.py.
    RUN_STREAM_FANOUT: str = "memory"            # "memory" | "redis"
    # Agent liveness: a run is "stale" when its last_seen is older than this. Heartbeats
    # and telemetry events bump last_seen; the reaper flips timed-out running runs to stale.
    RUN_HEARTBEAT_TIMEOUT_SECS: int = 300        # 5 min with no ping/event ⇒ stale
    RUN_REAPER_INTERVAL_SECS: int = 60           # how often the celery-beat reaper sweeps
    # Abandoned claim locks (agent-safety hardening C): once a run has been silent this long, the
    # reaper frees the issue lock it held so another agent can claim it. Claim locks with no live run
    # at all are freed after ORPHAN_LOCK_SECS. Human manual locks are never touched.
    RUN_REAPER_RELEASES_LOCKS: bool = True
    LOCK_RELEASE_GRACE_SECS: int = 900           # heartbeat timeout + 10 min
    ORPHAN_LOCK_SECS: int = 86400                # 24h
    # How often the reconcile sweep resumes LangGraph runs whose coding delegation finished but
    # whose completion callback was missed (atlas #259 M5).
    GRAPH_RECONCILE_INTERVAL_SECS: int = 60
    # Pipeline crash-recovery backstop (atlas #539). task_acks_late already redelivers a crashed
    # execute_pipeline (now idempotent), so this only re-launches the residual: a run stuck
    # 'running' past the timeout whose in-flight node has no live agent run (message truly lost /
    # node crash without redelivery). Timeout is generous — a long node stays alive via its agent
    # run's heartbeat, so it's never falsely reaped regardless of this value.
    PIPELINE_REAPER_TIMEOUT_SECS: int = 900      # 15 min stuck w/ no live task ⇒ re-launch
    PIPELINE_REAPER_INTERVAL_SECS: int = 120     # how often the pipeline reaper sweeps

    # LiteLLM Proxy spend gateway (atlas #490). When enabled, platform LLM calls route through
    # the self-hosted proxy (private URL) so every call is metered + attributed; the proxy holds
    # the provider keys. Off by default + callers fall back to the direct provider call, so a
    # proxy outage never breaks AI. LLM_PROXY_API_KEY is the proxy master key (P2) / a per-workspace
    # virtual key (P3).
    LLM_PROXY_ENABLED: bool = False
    LLM_PROXY_URL: Optional[str] = None        # e.g. http://litellm-proxy.railway.internal:4000
    LLM_PROXY_API_KEY: Optional[str] = None
    # The proxy MASTER key — used only for admin ops (minting/updating per-workspace virtual keys
    # + reading spend, atlas #493). Never a per-call key. Falls back to LLM_PROXY_API_KEY.
    LLM_PROXY_MASTER_KEY: Optional[str] = None
    # PUBLIC proxy URL — for the Freestyle VM agent (atlas #496), which runs off-Railway and can't
    # reach the private URL. The VM's Claude SDK gets ANTHROPIC_BASE_URL=<this>/anthropic + the
    # workspace virtual key. Unset → VM calls stay direct (untracked).
    LLM_PROXY_PUBLIC_URL: Optional[str] = None

    # Dedup (LLM duplicate detection). No-ops without an embeddings key (fail-open).
    OPENAI_API_KEY: Optional[str] = None
    DEDUP_ENABLED: bool = True
    DEDUP_EMBEDDING_MODEL: str = "text-embedding-3-small"  # 1536 dims (matches the vector column)
    DEDUP_ADJUDICATION_MODEL: str = "gpt-4o-mini"          # LiteLLM model id for adjudication
    DEDUP_SIMILARITY_FLOOR: float = 0.70    # below this cosine sim → skip LLM, treat as new
    DEDUP_CONFIDENCE_HIGH: float = 0.80     # ≥ → auto-act (dup/link); below → agent review
    DEDUP_CANDIDATE_K: int = 10             # top-K candidates fed to adjudication
    DEDUP_WINDOW_DAYS: int = 90             # only consider tickets created within this window

    # Cross-encoder reranking for retrieval precision (atlas #263). A bi-encoder (embedding cosine)
    # is fast but coarse; reranking the top-K candidates with a cross-encoder is the biggest single
    # lever on /ask relevance. Provider-agnostic via LiteLLM's rerank API. FAIL-OPEN: no key → the
    # rerank stage no-ops and retrieval keeps its bi-encoder + lexical ordering. Set RERANK_API_KEY
    # (a Cohere/Jina/Voyage key matching RERANK_MODEL's provider) to activate it.
    RERANK_ENABLED: bool = True
    RERANK_MODEL: str = "cohere/rerank-english-v3.0"   # LiteLLM rerank model id
    RERANK_API_KEY: Optional[str] = None
    RERANK_MIN_SCORE: float = 0.30          # drop candidates below this rerank relevance (noise floor)

    # Known-Issue agent — an autonomous tool-using LLM loop (LiteLLM/OpenAI) that
    # searches tickets + KB to decide if a ticket matches a known incident. No-ops
    # without OPENAI_API_KEY (triage falls back to the single-shot dedup verdict).
    KNOWN_ISSUE_AGENT_ENABLED: bool = True
    KNOWN_ISSUE_AGENT_MODEL: str = "gpt-4o-mini"   # LiteLLM model id
    KNOWN_ISSUE_AGENT_MAX_STEPS: int = 4           # tool-call iterations before forcing an answer

    # Coding agent — an autonomous tool-using loop (Anthropic) that reads/edits files
    # and runs commands inside a single workspace directory. "Claude Code, in-process":
    # same read/write/edit/list/grep/bash toolset, driven by the Anthropic tool-use API.
    # Reuses ANTHROPIC_API_KEY; no-ops (raises a clear error) when it's unset. See app/agent/.
    CODING_AGENT_ENABLED: bool = True
    CODING_AGENT_MODEL: str = "claude-opus-4-8"    # latest/most capable; swap to sonnet for cost
    CODING_AGENT_MAX_STEPS: int = 40               # tool-call iterations before forcing a final answer
    CODING_AGENT_MAX_TOKENS: int = 8192            # per-turn output cap
    CODING_AGENT_BASH_TIMEOUT: int = 120           # seconds a single run_bash command may run
    # Safety valve for the trigger API (POST /runs/agent). When False (default) the endpoint
    # refuses to enable write_file/edit_file/run_bash — the API-launched agent is read-only.
    # Only flip to True where the worker is ISOLATED (own container, workspace-only mount, no
    # platform secrets), because those tools execute wherever the celery worker runs.
    CODING_AGENT_ALLOW_EXEC: bool = False
    # Base directory holding local repo checkouts, mapped as <root>/<owner>/<repo> (or
    # <root>/<repo>). The trigger API (POST /runs/agent) resolves a repo to its checkout here
    # rather than trusting a client-supplied path. Unset ⇒ the API can't launch an agent
    # (on-demand cloning is a separate provisioning step). e.g. "/workspaces".
    CODING_AGENT_WORKSPACE_ROOT: Optional[str] = None

    # KnowledgeHub via Onyx Cloud (RAG search/answer). No-ops without an API key.
    # Per-customer isolation = a document set per customer; queries are filtered to it
    # (+ the org set). NOTE: KB content lives in Onyx (Onyx Cloud) — vet residency.
    ONYX_API_URL: str = "https://cloud.onyx.app/api"
    ONYX_API_KEY: Optional[str] = None
    ONYX_ENABLED: bool = True
    ONYX_ORG_DOCUMENT_SET: str = "org-knowledge"   # shared/org-wide workspace
    # Connector-credential pair the ingestion API writes into. Optional — when unset
    # Onyx routes to the default ingestion cc-pair. Isolation is by document_set/metadata.
    ONYX_CC_PAIR_ID: Optional[int] = None
    # Auto-index a workspace's documents/specs into a per-workspace Onyx project
    # (document set named after the workspace) on create/revision. Manual /onyx/reindex still works.
    # OFF by default: workspace-doc retrieval runs on in-house pgvector (context_assembly); nothing
    # reads those docs back from Onyx (Onyx's query side is scoped to the support/customer KB), so this
    # per-mutation indexing was write-only overhead. Onyx stays enabled for the support KB path.
    ONYX_AUTO_INDEX_DOCS: bool = False

    # OpenFGA (ReBAC for the documents/folders graph — the "Confluence for agents"
    # permission layer). OFF until a store is provisioned; while off the Casbin path
    # stays authoritative and app/rbac/fga.py is a no-op. Provision with
    # scripts/fga_bootstrap.py (sets FGA_STORE_ID + FGA_AUTHORIZATION_MODEL_ID), then
    # backfill tuples with scripts/fga_backfill.py before flipping RBAC_FGA_ENABLED on.
    RBAC_FGA_ENABLED: bool = False
    FGA_API_URL: str = "http://localhost:8080"
    FGA_STORE_ID: Optional[str] = None
    FGA_AUTHORIZATION_MODEL_ID: Optional[str] = None   # pin the model; None = store's latest
    FGA_API_TOKEN: Optional[str] = None                # optional preshared-key auth (Bearer)

    # Development
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"

    class Config:
        env_file = _ENV_FILES
        case_sensitive = True
        # Tolerate unknown vars: the monorepo-root .env is shared across services (api,
        # worker, mcp client, etc.), so it carries keys this service doesn't define (e.g.
        # the MCP client's GPM_API_KEY). 'forbid' would crash boot on any such var.
        extra = "ignore"


# Create global settings instance
settings = Settings()