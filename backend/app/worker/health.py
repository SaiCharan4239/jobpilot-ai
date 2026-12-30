"""For the container: succeeds while the scheduler reaches the worker."""

import sys

from app.services.automation.heartbeat import is_running

if __name__ == "__main__":
    sys.exit(0 if is_running() else 1)
