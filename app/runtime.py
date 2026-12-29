"""Linux container startup. A failed service terminates the container for restart."""

import signal
import subprocess
import sys
import time
from types import FrameType

import django
from django.core.management import call_command

from documents.repositories import migration_lock

_WEB = (
    sys.executable,
    "-m",
    "gunicorn",
    "--bind=0.0.0.0:8000",
    "--workers=2",
    "--threads=1",
    "--graceful-timeout=20",
    "--no-control-socket",
    "django.core.wsgi:get_wsgi_application()",
)
_WORKER = (sys.executable, "manage.py", "worker")


def main() -> int:
    django.setup()
    with migration_lock():
        call_command("migrate", interactive=False)
    call_command("collectstatic", interactive=False, verbosity=0)

    stopping = False

    def shutdown(_signum: int, _frame: FrameType | None) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    children: list[subprocess.Popen[bytes]] = []
    try:
        for command in (_WEB, _WORKER):
            children.append(subprocess.Popen(command))  # noqa: S603 -- fixed commands, no shell
        while not stopping:
            if any(child.poll() is not None for child in children):
                return 1
            time.sleep(0.25)
        return 0
    finally:
        for child in children:
            child.terminate()
        deadline = time.monotonic() + 25
        for child in children:
            try:
                child.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
