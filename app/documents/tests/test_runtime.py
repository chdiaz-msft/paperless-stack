import signal
import subprocess
from unittest.mock import Mock, call, patch

import pytest

import runtime


def test_migration_failure_releases_lock_without_launching_services() -> None:
    with (
        patch("documents.repositories.connection") as connection,
        patch.object(runtime, "call_command", side_effect=RuntimeError("migration failed")),
        patch.object(subprocess, "Popen") as launch,
        pytest.raises(RuntimeError, match="migration failed"),
    ):
        runtime.main()
    connection.close.assert_called_once()
    launch.assert_not_called()


@pytest.mark.parametrize("shutdown", [True, False])
def test_shutdown_or_dead_worker_stops_both_services(shutdown: bool) -> None:
    web, worker = Mock(), Mock()
    web.poll.return_value = None
    worker.poll.return_value = None if shutdown else 1
    if not shutdown:
        web.wait.side_effect = [subprocess.TimeoutExpired("web", 25), 0]
    with (
        patch.object(runtime, "migration_lock"),
        patch.object(runtime, "call_command") as command,
        patch.object(signal, "signal") as listen,
        patch.object(subprocess, "Popen", side_effect=[web, worker]) as launch,
        patch("runtime.time.sleep") as sleep,
    ):
        sleep.side_effect = lambda _: listen.call_args_list[0].args[1](signal.SIGTERM, None)
        assert runtime.main() == (0 if shutdown else 1)
    assert command.call_args_list == [
        call("migrate", interactive=False),
        call("collectstatic", interactive=False, verbosity=0),
    ]
    assert launch.call_count == 2
    worker.terminate.assert_called_once()
    worker.wait.assert_called_once()
    web.terminate.assert_called_once()
    if shutdown:
        web.kill.assert_not_called()
    else:
        web.kill.assert_called_once()
        assert web.wait.call_count == 2
