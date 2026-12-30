"""The background service.

Worker:    celery -A app.worker.main worker --pool threads --concurrency 8
Scheduler: celery -A app.worker.main beat

The scheduler only says "look now" once a minute. What is due is stored in the database, so
nothing is lost or done twice when either of them restarts.
"""

import logging

from celery import Celery
from celery.signals import setup_logging

from app.core.config import get_settings

settings = get_settings()
app = Celery("jobpilot", broker=settings.redis_url, include=["app.worker.tasks"])
app.conf.update(
    task_always_eager=settings.tasks_eager,
    task_eager_propagates=settings.tasks_eager,
    task_ignore_result=True,
    task_default_queue="jobpilot",
    timezone="UTC",
    broker_connection_retry_on_startup=True,
    broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 10},
    worker_prefetch_multiplier=1,
    beat_schedule={
        # Expired ticks are dropped, so they do not pile up while the worker is off.
        "tick": {"task": "tick", "schedule": 60, "options": {"expires": 50}},
        "clean-up": {"task": "clean_up", "schedule": 3600, "options": {"expires": 3000}},
    },
)


@setup_logging.connect
def _logging(**_: object) -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s", force=True
    )
