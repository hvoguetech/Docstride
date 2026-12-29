"""Main FastAPI application."""

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import DataError, SQLAlchemyError
from sqlalchemy.orm.exc import StaleDataError

logger = logging.getLogger(__name__)

from .core.config import settings
from .auth.routes import router as auth_router
from .auth.oauth import router as google_oauth_router
from .middleware.rate_limit import limiter
from .services import run_stream


# The MCP server agents connect to is served by this app at /mcp (app/mcp_server.py). Built with the
# hosted-transport settings (stateless HTTP, no localhost-only Host check); MCP_ENABLED=false turns it off.
_MCP_ENABLED = os.environ.get("MCP_ENABLED", "true").lower() not in ("0", "false", "no")
if _MCP_ENABLED:
    os.environ.setdefault("MCP_TRANSPORT", "streamable-http")
    from . import mcp_server


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Live run/fleet SSE fan-out: in redis mode, start this process's pub/sub listener
    # so SSE clients here see publishes from other replicas (no-op in memory mode).
    await run_stream.start_listener()
    try:
        if _mcp_sessions is not None:
            async with _mcp_sessions.run():
                yield
        else:
            yield
    finally:
        await run_stream.stop_listener()


app = FastAPI(
    title=settings.PROJECT_NAME,
    description=settings.DESCRIPTION,
    version=settings.VERSION,
    openapi_url=f"{settings.API_V1_STR}/openapi.json",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# Rate limiting
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# CORS middleware — allow configured origins + Railway domains
import os
cors_origins = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
for origin in settings.BACKEND_CORS_ORIGINS:
    origin_str = str(origin).rstrip("/")
    if origin_str not in cors_origins:
        cors_origins.append(origin_str)
railway_domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
if railway_domain:
    cors_origins.append(f"https://{railway_domain}")

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# TrustedHostMiddleware removed — was blocking CORS preflight requests


@app.middleware("http")
async def _idempotency(request, call_next):
    """Idempotency-Key on writes: applied once, retries get the stored response (agent-readiness M4.3)."""
    from .services import idempotency
    return await idempotency.middleware(request, call_next)


@app.middleware("http")
async def _key_deprecation_header(request, call_next):
    """Unscoped (legacy) agent keys get a Deprecation header on every response (agent-readiness M3.4);
    services/key_guard sets the flag during auth."""
    response = await call_next(request)
    note = getattr(request.state, "key_deprecation", None)
    if note:
        response.headers["Deprecation"] = "true"
        safe = note.encode("ascii", "replace").decode("ascii").replace('"', "'")
        response.headers["Warning"] = f'299 - "{safe}"'
    return response


# DB error handlers. Registered specific exceptions are handled by Starlette's inner
# ExceptionMiddleware, so their responses pass back out through CORSMiddleware and carry
# the Access-Control-Allow-Origin header — unlike unhandled 500s, which bypass CORS and
# show up in the browser as confusing "No Access-Control-Allow-Origin" errors.
@app.exception_handler(DataError)
async def _data_error_handler(request: Request, exc: DataError):
    # e.g. a non-UUID id in a path param ('doc-5') -> treat as not found, not a 500.
    return JSONResponse(status_code=404, content={"detail": "Resource not found or invalid identifier"})


@app.exception_handler(SQLAlchemyError)
async def _sqlalchemy_error_handler(request: Request, exc: SQLAlchemyError):
    # Two changes to the same thing at once: the loser gets a 409 it can retry, not a 500.
    code = getattr(getattr(exc, "orig", None), "pgcode", None)
    if code in ("55P03", "40P01", "40001") or isinstance(exc, StaleDataError):
        # lock wait timed out / deadlock / serialization failure / the row changed or went under us
        logger.warning("Concurrent change (%s) on %s %s", code or type(exc).__name__, request.method, request.url.path)
        return JSONResponse(status_code=409, content={"detail": "Someone else is changing this right now — try again in a moment"})
    if code == "23505":
        logger.warning("Duplicate (unique violation) on %s %s: %s", request.method, request.url.path, exc.orig)
        return JSONResponse(status_code=409, content={"detail": "That already exists — someone may have just added it. Refresh and try again."})
    logger.exception("Unhandled database error")
    return JSONResponse(status_code=500, content={"detail": "Database error"})


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "Ramanaos API",
        "version": settings.VERSION,
        "docs": "/docs"
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "version": settings.VERSION}


@app.get("/health/ready")
async def health_ready():
    """Readiness probe that actually exercises the ORM + DB, so a mapper-init failure or DB outage
    returns 503 here — unlike ``/health`` (a static 200), which masked the ChangeEvent mapper outage.
    The post-deploy smoke check in ``scripts/deploy.sh`` hits this and fails a deploy that comes up
    unhealthy."""
    from .core.database import SessionLocal
    from .models.user import User
    db = SessionLocal()
    try:
        db.query(User.id).limit(1).all()   # forces configure_mappers() + a live query
        return {"ready": True, "version": settings.VERSION}
    except Exception:
        logger.exception("readiness probe failed")
        return JSONResponse(status_code=503, content={"ready": False})
    finally:
        db.close()


# Import all API routers
from .api.repositories import router as repositories_router
from .api.issues import router as issues_router
from .api.groups import router as groups_router
from .api.releases import router as releases_router
from .api.projects import router as projects_router
from .api.documents import router as documents_router
from .api.document_annotations import router as document_annotations_router
from .api.document_enhancements import (
    repo_router as document_enhancements_repo_router,
    ws_router as document_enhancements_ws_router,
)
from .api.chat_sessions import router as chat_sessions_router
from .api.document_fields import router as document_fields_router
from .api.folders import router as folders_router
from .api.automations import router as automations_router
from .api.assistant import router as assistant_router
from .api.assistant_ws import router as assistant_ws_router
from .api.mentions import router as mentions_router
from .api.workspaces import router as workspaces_router
from .api.workspace_scoped import router as workspace_scoped_router
from .api.linked_prs import router as linked_prs_router
from .api.linked_commits import router as linked_commits_router
from .api.document_links import router as document_links_router
from .api.spec_context import router as spec_context_router
from .api.locate import router as locate_router
from .api.workflow_settings import router as workflow_settings_router, workflow_ws_router
from .api.notifications import router as notifications_router
from .api.inbox import router as inbox_router
from .api.attachments import router as attachments_router
from .api.agent_journal import router as agent_journal_router
from .api.issue_files import router as issue_files_router
from .api.agent_changes import router as agent_changes_router
from .api.issue_next import router as issue_next_router
from .api.tracks import ws_tracks_router, repo_track_router, issue_phases_router
from .api.checks import router as checks_router
from .api.builds import router as builds_router
from .api.feedback import router as feedback_router
from .api.feedback_types import router as feedback_types_router
from .api.repo_statuses import router as repo_statuses_router
from .api.issue_subscribers import router as issue_subscribers_router
from .api.issue_reactions import router as issue_reactions_router
from .api.issue_time_in_status import router as issue_time_in_status_router
from .api.favorites import router as favorites_router
from .api.issue_templates import router as issue_templates_router
from .api.saved_views import router as saved_views_router
from .api.issue_subscribed import router as issue_subscribed_router
from .api.comment_actions import router as comment_actions_router
from .api.issue_keys import suggest_router as repo_identifier_router, keys_router as issue_keys_router, names_router as project_names_router
from .services import rounds as _rounds  # noqa: E402 — a closed issue accepts its open round
_rounds.register()
from .api.progress_sinks import router as progress_sinks_router
from .api.notes import router as notes_router
from .api.gates import router as gates_router
from .api.agent import router as agent_router
from .api.members import router as members_router
from .api.teams import router as teams_router
from .api.invitations import router as invitations_router, accept_router as invitations_accept_router
from .api.prompts import prompts_repo_router, prompts_ws_router
from .api.document_categories import categories_repo_router, categories_ws_router
from .api.document_templates import templates_ws_router
from .api.type_sets import type_sets_ws_router
from .api.skills import skills_repo_router, skills_ws_router
from .api.agents import agents_ws_router, agents_repo_router
from .api.commands import commands_ws_router, agent_transport_router, command_hooks_router
from .api.approvals import approvals_router
from .api.agent_roles import agent_roles_ws_router
from .api.agent_pipelines import agent_pipelines_ws_router
from .api.connectors import connectors_ws_router
from .api.connector_oauth import connector_oauth_router
from .api.spec_pipeline_graphs import spec_pipeline_graphs_ws_router
from .api.spec_studio import router as spec_studio_router
from .api.change_events import router as change_events_router
from .api.assumptions import router as assumptions_router
from .api.migration import router as migration_router
from .api.preview import router as preview_router
from .api.builder import router as builder_router
from .api.reflection import router as reflection_router
from .api.engineering_memory import router as engineering_memory_router
from .api.agent_bridge import router as agent_bridge_router
from .api.ai_stages import admin_router as ai_stage_admin_router, owner_router as ai_stage_owner_router
from .api.semantica import router as semantica_router
from .api.tech_stack import workspace_router as tech_stack_ws_router, repo_router as tech_stack_repo_router
from .api.code_index import router as code_index_router
from .api.beads_api import router as beads_router
from .api.reviews import router as reviews_router
from .api.context import router as context_router
from .api.graph import router as graph_router, ws_router as graph_ws_router
from .api.sync import (
    ws_router as sync_ws_router,
    webhook_router as sync_webhook_router,
    repo_router as sync_repo_router,
)
from .api.runs import router as runs_router
from .api.run_analysis import router as run_analysis_router
from .api.proposals import router as proposals_router
from .api.decisions import router as decisions_router
from .api.activity import router as activity_router
from .api.telemetry import router as telemetry_router
from .api.fleet import router as fleet_router
from .api.artifacts import router as artifacts_router, public_router as artifacts_public_router
from .api.support import connectors_router, support_router, me_support_router
from .api.slack import slack_ws_router, slack_oauth_router
from .api.github import (
    github_ws_router, github_repo_router, github_setup_router, github_webhook_router,
    github_oauth_router,
)
from .api.document_lifecycle import ws_lifecycle_router, ws_doc_lifecycle_router, repo_doc_lifecycle_router
from .services import github_doc_mirror as _github_doc_mirror  # noqa: F401 — registers the live-version → GitHub mirror hook

# API routes
app.include_router(auth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth"])
app.include_router(google_oauth_router, prefix=f"{settings.API_V1_STR}/auth", tags=["auth-oauth"])
app.include_router(repositories_router, prefix=f"{settings.API_V1_STR}/repos", tags=["repositories"])
app.include_router(workspaces_router, prefix=f"{settings.API_V1_STR}/workspaces", tags=["workspaces"])
app.include_router(semantica_router, prefix=f"{settings.API_V1_STR}/admin/semantica", tags=["semantica"])
app.include_router(notifications_router, prefix=f"{settings.API_V1_STR}/notifications", tags=["notifications"])
app.include_router(inbox_router, prefix=f"{settings.API_V1_STR}/me/mentions", tags=["inbox"])
app.include_router(attachments_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["attachments"])
app.include_router(agent_journal_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["agent-journal"])
app.include_router(issue_files_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["issue-files"])
app.include_router(agent_changes_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/agent-changes", tags=["agent-changes"])
app.include_router(issue_next_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["issue-next"])
app.include_router(issue_phases_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["tracks"])
app.include_router(repo_track_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["tracks"])
app.include_router(repo_statuses_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/statuses", tags=["statuses"])
app.include_router(issue_subscribers_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/subscribers", tags=["issues"])
app.include_router(issue_reactions_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/reactions", tags=["issues"])
app.include_router(issue_time_in_status_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/time-in-status", tags=["issues"])
app.include_router(issue_templates_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issue-templates", tags=["issues"])
app.include_router(saved_views_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/views", tags=["issues"])
app.include_router(favorites_router, prefix=f"{settings.API_V1_STR}/favorites", tags=["favorites"])
app.include_router(issue_subscribed_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/subscribed-issues", tags=["issues"])
app.include_router(comment_actions_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/comments/{{comment_id}}", tags=["issues"])
app.include_router(repo_identifier_router, prefix=f"{settings.API_V1_STR}/repo-identifiers", tags=["repositories"])
app.include_router(issue_keys_router, prefix=f"{settings.API_V1_STR}/issue-keys", tags=["issues"])
app.include_router(project_names_router, prefix=f"{settings.API_V1_STR}/project-names", tags=["repositories"])
app.include_router(ws_tracks_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/tracks", tags=["tracks"])
app.include_router(checks_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["checks"])
app.include_router(builds_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["builds"])
app.include_router(feedback_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["feedback"])
app.include_router(feedback_types_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/feedback-types", tags=["feedback"])
app.include_router(progress_sinks_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/progress-sinks", tags=["progress-sinks"])
app.include_router(reviews_router, prefix=f"{settings.API_V1_STR}/reviews", tags=["reviews"])
app.include_router(members_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/members", tags=["members"])
app.include_router(chat_sessions_router, prefix=settings.API_V1_STR, tags=["chat-sessions"])
app.include_router(change_events_router, prefix=settings.API_V1_STR, tags=["change-events"])
app.include_router(assumptions_router, prefix=settings.API_V1_STR, tags=["assumptions"])
app.include_router(document_fields_router, prefix=settings.API_V1_STR, tags=["document-fields"])
app.include_router(teams_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/teams", tags=["teams"])
app.include_router(invitations_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/invitations", tags=["invitations"])
# Token-scoped accept — no slug in the path (the invite token resolves the workspace).
app.include_router(invitations_accept_router, prefix=f"{settings.API_V1_STR}/invitations", tags=["invitations"])
app.include_router(workspace_scoped_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}", tags=["workspace"])

# Repository-scoped routes
app.include_router(issues_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues", tags=["issues"])
app.include_router(groups_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/groups", tags=["groups"])
app.include_router(releases_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/releases", tags=["releases"])
app.include_router(projects_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/projects", tags=["projects"])
app.include_router(documents_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/documents", tags=["documents"])
app.include_router(document_annotations_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/documents", tags=["document-annotations"])
app.include_router(document_enhancements_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/documents", tags=["document-enhancements"])
app.include_router(document_enhancements_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}", tags=["document-enhancements"])
app.include_router(notes_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/notes", tags=["notes"])
app.include_router(folders_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/folders", tags=["folders"])
app.include_router(automations_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/automations", tags=["automations"])
app.include_router(assistant_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/assistant", tags=["assistant"])
app.include_router(assistant_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/assistant", tags=["assistant"])
app.include_router(mentions_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/mentions", tags=["mentions"])
app.include_router(linked_prs_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/prs", tags=["linked-prs"])
app.include_router(linked_commits_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/issues/{{number}}/commits", tags=["linked-commits"])
app.include_router(document_links_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["document-links"])
app.include_router(spec_context_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["spec-context"])
app.include_router(locate_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["locate"])
app.include_router(workflow_settings_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["workflows"])
app.include_router(workflow_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}", tags=["workflows"])
app.include_router(gates_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/gates", tags=["gates"])
app.include_router(prompts_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/prompts", tags=["prompts"])
app.include_router(prompts_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/prompts", tags=["prompts"])
app.include_router(categories_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/document-categories", tags=["document-categories"])
app.include_router(categories_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/document-categories", tags=["document-categories"])
app.include_router(templates_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/document-templates", tags=["document-templates"])
app.include_router(type_sets_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/type-sets", tags=["type-sets"])
app.include_router(skills_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/skills", tags=["skills"])
app.include_router(skills_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/skills", tags=["skills"])
app.include_router(agents_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/agents", tags=["agents"])
app.include_router(agents_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/agents", tags=["agents"])
app.include_router(commands_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/commands", tags=["commands"])
app.include_router(agent_transport_router, prefix=f"{settings.API_V1_STR}/agent", tags=["commands"])
app.include_router(command_hooks_router, prefix=f"{settings.API_V1_STR}/hooks", tags=["commands"])
app.include_router(approvals_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/approvals", tags=["approvals"])
app.include_router(agent_roles_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/agent-roles", tags=["agents"])
app.include_router(agent_pipelines_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/agent-pipelines", tags=["agents"])
app.include_router(connectors_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/connectors", tags=["connectors"])
app.include_router(connector_oauth_router, prefix=f"{settings.API_V1_STR}/connector-oauth", tags=["connectors"])
app.include_router(spec_pipeline_graphs_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/spec-pipeline-graphs", tags=["spec-pipelines"])
app.include_router(spec_studio_router, prefix=f"{settings.API_V1_STR}/studio", tags=["spec-studio"])
app.include_router(migration_router, prefix=f"{settings.API_V1_STR}/migration", tags=["migration"])
app.include_router(preview_router, prefix=f"{settings.API_V1_STR}/studio/preview", tags=["preview"])
app.include_router(builder_router, prefix=f"{settings.API_V1_STR}/builder", tags=["builder"])
app.include_router(reflection_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/lessons", tags=["reflection"])
app.include_router(engineering_memory_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/memory", tags=["engineering-memory"])
app.include_router(ai_stage_admin_router, prefix=f"{settings.API_V1_STR}/admin/ai-stages", tags=["ai-stages-admin"])
app.include_router(ai_stage_owner_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/ai-stages", tags=["ai-stages-owner"])
app.include_router(tech_stack_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/tech-stack", tags=["tech-stack"])
app.include_router(tech_stack_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/tech-stack", tags=["tech-stack"])
app.include_router(code_index_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/code-index", tags=["code-index"])
app.include_router(agent_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/agent", tags=["agent"])
app.include_router(beads_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/tasks", tags=["tasks"])
# Back-compat alias: the same router also answers on the legacy /beads path so old/cached
# clients keep working during the rename rollout. Hidden from the OpenAPI docs (canonical = /tasks).
app.include_router(beads_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/beads", tags=["tasks"], include_in_schema=False)
app.include_router(context_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/context", tags=["context"])
app.include_router(graph_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/graph", tags=["graph"])
app.include_router(graph_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/graph", tags=["graph"])
# External-tracker 2-way sync (atlas #412): owner-gated config under the workspace, plus the
# PUBLIC (HMAC-verified) inbound webhook. Importing .api.sync also registers the outbound
# issue-event → push trigger on the event bus.
app.include_router(sync_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/sync", tags=["sync"])
app.include_router(sync_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/sync", tags=["sync"])
app.include_router(sync_webhook_router, prefix=f"{settings.API_V1_STR}/sync/webhook", tags=["sync"])
# run_analysis is a SECOND router on the /runs prefix (nhi.10 deep-debugging). It is
# registered BEFORE runs_router so its static path GET /runs/diff matches ahead of
# runs_router's GET /runs/{run_id} (which would otherwise capture "diff" as a run id).
app.include_router(run_analysis_router, prefix=f"{settings.API_V1_STR}/runs", tags=["runs"])
app.include_router(runs_router, prefix=f"{settings.API_V1_STR}/runs", tags=["runs"])
app.include_router(agent_bridge_router, prefix=f"{settings.API_V1_STR}/runs", tags=["agent-bridge"])
app.include_router(proposals_router, prefix=f"{settings.API_V1_STR}/proposals", tags=["proposals"])
app.include_router(decisions_router, prefix=f"{settings.API_V1_STR}/decisions", tags=["decisions"])
app.include_router(telemetry_router, prefix=f"{settings.API_V1_STR}/telemetry", tags=["telemetry"])
app.include_router(fleet_router, prefix=f"{settings.API_V1_STR}/fleet", tags=["fleet"])
app.include_router(activity_router, prefix=f"{settings.API_V1_STR}/activity", tags=["activity"])
# CI/CD quality gates (c6g.3): flat HMAC-authenticated ingest + repo-scoped admin.
# Customer-support: inbound webhooks stay global (token-routed); the support console
# + portal are scoped under a workspace.
app.include_router(connectors_router, prefix=f"{settings.API_V1_STR}/connectors", tags=["connectors"])
app.include_router(support_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/support", tags=["support"])
# User-scoped support (workspace-agnostic) — powers the global nav Support flyout.
app.include_router(me_support_router, prefix=f"{settings.API_V1_STR}/me/support", tags=["support"])
# Slack app install (OAuth) — owner-authed per workspace + the global OAuth callback.
# NOTE: /{slug}/slack is already the outbound-notification settings endpoint, so the
# bot-install surface lives under /{slug}/slack-app to avoid the route collision.
app.include_router(slack_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/slack-app", tags=["slack"])
app.include_router(slack_oauth_router, prefix=f"{settings.API_V1_STR}/slack", tags=["slack"])
# GitHub App (tokenless): owner-authed per-workspace surface + global install callback +
# global webhook endpoint (HMAC-verified, routed to a workspace by installation_id).
app.include_router(github_ws_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/github", tags=["github"])
app.include_router(github_repo_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/github", tags=["github"])
app.include_router(github_setup_router, prefix=f"{settings.API_V1_STR}/github", tags=["github"])
app.include_router(github_oauth_router, prefix=f"{settings.API_V1_STR}/github", tags=["github"])
app.include_router(github_webhook_router, prefix=f"{settings.API_V1_STR}/github", tags=["github"])
# Artifacts: release/issue asset endpoints under the repo prefix; public share links at root.
app.include_router(artifacts_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}", tags=["artifacts"])
app.include_router(artifacts_public_router, tags=["artifacts-public"])
app.include_router(ws_lifecycle_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}", tags=["document-lifecycle"])
app.include_router(ws_doc_lifecycle_router, prefix=f"{settings.API_V1_STR}/workspaces/{{slug}}/documents", tags=["document-lifecycle"])
app.include_router(repo_doc_lifecycle_router, prefix=f"{settings.API_V1_STR}/repos/{{owner}}/{{repo}}/documents", tags=["document-lifecycle"])

# Inngest durable pipeline runtime (atlas #539 P1.5). INERT unless INNGEST_ENABLED: registers the
# runtime on the PipelineRuntime port + mounts the serve endpoint Inngest calls back over HTTP.
from .services import inngest_runtime  # noqa: E402
inngest_runtime.register_if_enabled()
inngest_runtime.mount(app)


# Agents' MCP endpoint (/mcp). Mounted last so its InboundGuard is the outermost middleware for /mcp.
_mcp_sessions = mcp_server.mount_on(app) if _MCP_ENABLED else None
