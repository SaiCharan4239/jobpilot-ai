"""Hand work to the background service."""

import logging

from celery import Task
from kombu.exceptions import OperationalError

log = logging.getLogger(__name__)


def dispatch(task: Task, *args: object) -> None:
    """Called after the response was sent. Without a queue, the work is done here instead."""
    try:
        task.apply_async(args=args, retry=False)
    except OperationalError:
        log.warning("The queue is not reachable. Running %s in the web server.", task.name)
        task.run(*args)
