"""Celery application — async task queue for support intake / dedup / notifications.

Broker + result backend are Redis (Railway provides it in prod). In tests we set
``task_always_eager`` so tasks run in-process synchronously (no broker needed).
Run a worker in prod with:  celery -A app.celery_app.celery worker -l info
"""

from celery import Celery

from .core.config import settings

celery = Celery(
    "support",
    broker=settings.CELERY_BROKER_URL or settings.REDIS_URL,
    backend=settings.CELERY_RESULT_BACKEND or settings.REDIS_URL,
    include=["app.tasks.support_tasks", "app.tasks.onyx_tasks", "app.tasks.run_reaper",
             "app.tasks.agent_tasks", "app.tasks.semantica_tasks", "app.tasks.doc_parse_tasks",
             "app.tasks.sync_tasks", "app.tasks.github_doc_mirror_tasks",
             "app.tasks.progress_sink_tasks", "app.tasks.orchestration_tasks"],
)

celery.conf.update(
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=True,        # surface task errors in eager mode (tests)
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,               # redeliver on worker crash (idempotency handles dups)
    worker_max_tasks_per_child=500,
    # Single-schedule liveness reaper: beat emits ONE task per interval (not per-replica),
    # marking runs with no heartbeat/event past the timeout as 'stale'. Requires a beat
    # process:  celery -A app.celery_app.celery beat -l info
    beat_schedule={
        "reap-stale-runs": {
            "task": "runs.reap_stale",
            "schedule": float(settings.RUN_REAPER_INTERVAL_SECS),
        },
        # Backstop for the LangGraph human/coding-in-the-loop: resume graph runs whose delegated
        # coding run finished but whose completion callback was missed (atlas #259 M5).
        "reconcile-waiting-graphs": {
            "task": "runs.reconcile_waiting_graphs",
            "schedule": float(settings.GRAPH_RECONCILE_INTERVAL_SECS),
        },
        # Backstop for pipeline crash recovery: re-launch runs stuck 'running' with no live task
        # (acks_late + idempotent replay handle the common case; this catches lost messages) — #539.
        "reconcile-stalled-pipelines": {
            "task": "pipelines.reconcile_stalled",
            "schedule": float(settings.PIPELINE_REAPER_INTERVAL_SECS),
        },
        # Semantica graph freshness backstop (atlas #628): periodic full reindex (incl. LLM terms) of
        # all workspaces — refreshes terms + catches anything the event-driven structural refresh missed.
        "semantica-reconcile": {
            "task": "semantica.reconcile_all",
            "schedule": float(settings.SEMANTICA_RECONCILE_INTERVAL_SECS),
        },
        # Freshness SLO sweep (atlas #631): flag/alert workspaces whose graph is stale past the SLO.
        # Agent orchestration (agent-readiness M4): retry failed event handlers, run due command
        # schedules (cron, minute resolution), prune delivered events / old idempotency keys daily.
        "events-retry-outbox": {"task": "events.retry_outbox", "schedule": 60.0},
        "commands-run-schedules": {"task": "commands.run_schedules", "schedule": 60.0},
        "orchestration-prune": {"task": "orchestration.prune", "schedule": 86400.0},
        # Daily digest of agent activity per workspace → Slack + the owner's notifications (M2.5).
        "agents-daily-digest": {"task": "agents.daily_digest", "schedule": 86400.0},
        "semantica-freshness-check": {
            "task": "semantica.check_freshness",
            "schedule": float(settings.SEMANTICA_FRESHNESS_CHECK_INTERVAL_SECS),
        },
    },
)

# Register the live-version → GitHub mirror hook in the worker too (tasks can publish revisions).
from .services import github_doc_mirror as _github_doc_mirror  # noqa: E402,F401
