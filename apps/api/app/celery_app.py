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
    include=["app.tasks.support_tasks", "app.tasks.onyx_tasks"],
)

celery.conf.update(
    task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
    task_eager_propagates=True,        # surface task errors in eager mode (tests)
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,               # redeliver on worker crash (idempotency handles dups)
    worker_max_tasks_per_child=500,
)
